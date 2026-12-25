"""Find a project on its builder's own website and collect that page's media.

Builder sites come from builders.json. Matching is deliberately strict: missing
a page is better than filing another project's photos under this one.
"""
import html as htmllib
import ipaddress
import json
import os
import re
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from .geo import ALIASES, STATES, city_key, slug
from .http import FetchError
from .models import add_models
from .sites import Project, sitemap_urls

BUILDERS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "builders.json")
COMPANY_WORDS = set("group developers developer development developments builders builder limited ltd pvt private llp "
                    "realty properties property projects constructions construction infra company co and the "
                    "housing corporation estates estate landmarks lifespaces realtors".split())
FILLER = set("project projects residential residences apartments apartment flats flat homes home villas villa plots "
             "township codename luxury new ongoing property properties in at by near for sale and the "
             "1 2 3 4 5 bhk".split())
NOT_PROJECT = re.compile(r"/(blogs?|news|events?|articles?|press|media|careers?|awards?|testimonials?|author|tag)(/|-|$)")
SUBPAGES = {"gallery", "plans", "floor-plans", "floor-plan", "photos", "images", "brochure"}
JUNK = re.compile(r"logo|icon|favicon|sprite|arrow|whatsapp|facebook|instagram|youtube|linkedin|twitter|placeholder|"
                  r"footer|header|/themes/|/flower/|maha-?rera|play\d*\.|plus\.|close\.|loader|avatar|/wfd/", re.I)
MEDIA = re.compile(r"\.(jpe?g|png|webp|avif|pdf)$", re.I)
MAX_FILES = 100
CITY_KEYS = {city_key(c) for cities in STATES.values() for c in cities} | set(ALIASES)


def load_builders(path=BUILDERS_FILE):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def site_of(builder, builders):
    """Longest configured name that the builder's name starts with."""
    key = slug(builder) + "-"
    found = [(len(slug(n)), url) for n, url in builders.items() if slug(n) and key.startswith(slug(n) + "-")]
    return max(found)[1] if found else None


def match_page(urls, name, builder, city, locality):
    """Pick the page for this project from a list of site URLs, or None."""
    brand = [w for w in slug(builder).split("-") if w and w not in COMPANY_WORDS]
    full = slug(name)
    words = [w for w in full.split("-") if w not in brand]
    if not words or all(w in FILLER for w in words):
        return None
    short = "-".join(words)
    places = set(slug(city).split("-")) | set(city_key(city).split("-")) | set(slug(locality).split("-"))
    ours = {slug(city), city_key(city)} | {a for a, c in ALIASES.items() if c == city_key(city)}
    best = None
    for url in urls:
        path = unquote(urlsplit(url).path).lower().rstrip("/")
        if NOT_PROJECT.search(path):
            continue
        leaf = re.sub(r"\.(html?|aspx|php)$", "", slug_path(path.rsplit("/", 1)[-1]))
        if not re.search(r"(^|-)(%s|%s)(-|$)" % (re.escape(full), re.escape(short)), leaf):
            continue
        whole = "-" + slug(path) + "-"
        in_city = any("-%s-" % c in whole for c in ours)
        if not in_city and any("-%s-" % c in whole for c in CITY_KEYS):
            continue
        extra = [w for w in leaf.split("-") if w and w not in set(full.split("-")) | set(brand) | places | FILLER]
        # A stray word may be the builder's own locality name, but only trust it within the right city.
        if len(extra) > (1 if in_city else 0) or any(re.search(r"\d|phase|tower|wing", w) for w in extra):
            continue
        score = (len(extra), not in_city, len(path))
        if best is None or score < best[0]:
            best = (score, url)
    return best[1] if best else None


def slug_path(text):
    return re.sub(r"[^a-z0-9.]+", "-", text).strip("-")


def _public(host):
    host = host.split(":")[0]
    if "." not in host or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        return True


def media_links(page_url, page):
    """Absolute https URLs of images and PDFs referenced by attributes, originals preferred."""
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    best = {}
    for attr, value in re.findall(r'\s([a-zA-Z-]+)\s*=\s*"([^"]+)"', page):
        value = htmllib.unescape(value)
        candidates = [c.strip().split(" ")[0] for c in value.split(", ")] if "srcset" in attr.lower() else [value.strip()]
        for link in candidates:
            url = urljoin(page_url, link)
            if "/_next/image" in url:
                url = urljoin(page_url, parse_qs(urlsplit(url).query).get("url", [""])[0])
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not MEDIA.search(parts.path) or not _public(parts.netloc):
                continue
            url = "https://" + parts.netloc + quote(unquote(parts.path)) + ("?" + parts.query if parts.query else "")
            if JUNK.search(unquote(parts.path)) and not re.search(r"plan", parts.path, re.I):
                continue
            # x.jpg, x.jpg.webp and resized copies of x are the same picture.
            key = re.sub(r"(\.(jpe?g|png|webp|avif))+$", "", unquote(parts.path).rsplit("/", 1)[-1].lower())
            resized = bool(re.search(r"/styles/|thumb|/grid/|/resize", parts.path, re.I))
            if key not in best or (best[key][0] and not resized):
                best[key] = (resized, url)
    return [u for _, u in best.values()]


def classify(url):
    """(category, label) of a media address, judged by its file name."""
    path = unquote(urlsplit(url).path).lower().rsplit("/", 1)[-1]
    if path.endswith(".pdf"):
        return "Documents", "brochure" if "brochure" in path else "document"
    if re.search(r"master[-_ ]?plan|site[-_ ]?plan|layout", path):
        return "Images/MasterPlans", "master-plan"
    if re.search(r"floor|unit[-_ ]?plan|bhk|plans?[-_ .]", path):
        return "Images/FloorPlans", "floor-plan"
    if re.search(r"qr[-_ ]?code", path):
        return "Documents", "rera-qr"
    return "Images/Photos", "photo"


class BuilderFinder:
    def __init__(self, client, builders=None):
        self.client = client
        self.builders = load_builders() if builders is None else builders
        self._urls = {}

    @staticmethod
    def _hosts(url):
        host = urlsplit(url).netloc
        bare = host[4:] if host.startswith("www.") else host
        return {bare, "www." + bare}

    def site_urls(self, site):
        """Every URL in the site's sitemaps (cached for the run)."""
        if site not in self._urls:
            hosts = self._hosts(site)
            queue = list(self.client.robots(urlsplit(site).netloc).sitemaps) or [urljoin(site, "/sitemap.xml")]
            seen, pages = set(), []
            while queue and len(seen) < 25:
                sitemap = re.sub(r"^http:", "https:", queue.pop(0))
                if sitemap in seen:
                    continue
                seen.add(sitemap)
                try:
                    urls = sitemap_urls(self.client.page(sitemap, hosts))
                except FetchError:
                    continue
                for u in urls:
                    u = re.sub(r"^http:", "https:", u)
                    (queue if re.search(r"\.xml(\.gz)?$", urlsplit(u).path) else pages).append(u)
            self._urls[site] = pages
        return self._urls[site]

    def collect(self, name, builder, state, city, locality, page_url=None):
        """Return a Project with the builder's media, or None when there is no confident match."""
        urls = []
        if not page_url:
            site = site_of(builder, self.builders)
            if not site:
                return None
            urls = self.site_urls(site)
            page_url = match_page(urls, name, builder, city, locality)
            if not page_url:
                return None
        hosts = self._hosts(page_url)
        base = page_url.rstrip("/")
        pages = [page_url] + [u for u in urls if u.startswith(base + "/")
                              and u[len(base) + 1:].strip("/").lower() in SUBPAGES]
        project = Project("builder", page_url, name, state, city, locality)
        links = []
        for i, url in enumerate(pages):
            try:
                body = self.client.page(url, hosts).decode("utf-8", "replace")
            except FetchError:
                if i == 0:
                    raise
                continue
            if i == 0:
                title = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
                project.details = {"title": htmllib.unescape(title.group(1)).strip() if title else ""}
            links += media_links(url, body)
            add_models(project, url, body, hosts)
        for url in list(dict.fromkeys(links))[:MAX_FILES]:
            category, label = classify(url)
            project.add(category, label, url)
        return project
