"""Best-effort support for a website without its own adapter."""
import html as htmllib
import json
import re
from urllib.parse import unquote, urlsplit

from .builder import MAX_FILES, NOT_PROJECT, BuilderFinder, classify, media_links
from .geo import ALIASES, city_key, slug
from .http import FetchError
from .sites import Project, site_for

LISTING = re.compile(r"for-(sale|rent|lease)|property-in|properties-in|projects-in|flats-in|apartments-in|bhk-|"
                     r"agents?|dealers|brokers|builders?-in|localit|pg-in|price-trends|/search")


class OtherSite:
    """A home page address is searched through its sitemap; any other address is read as one project page."""

    def __init__(self, url, state, city, locality=None):
        url = url.strip()
        url = re.sub(r"^http:", "https:", url) if "://" in url else "https://" + url
        parts = urlsplit(url)
        if parts.scheme != "https" or not re.fullmatch(r"([a-z0-9-]+\.)+[a-z]{2,}", parts.netloc.lower()):
            raise FetchError("'%s' is not a website address" % url)
        known = site_for(url)
        if known:
            raise FetchError("%s has its own checkbox; tick that instead" % known.domain)
        self.url, self.state, self.city, self.locality = url.split("#")[0], state, city, locality
        host = parts.netloc.lower()
        self.name = self.domain = host[4:] if host.startswith("www.") else host
        self.hosts = {self.domain, "www." + self.domain}

    def discover(self, client, city, locality=None):
        if urlsplit(self.url).path.strip("/"):
            return [self.url]
        ours = {slug(city), city_key(city)} | {a for a, c in ALIASES.items() if c == city_key(city)}
        found = []
        for u in BuilderFinder(client, {}).site_urls(self.url):
            path = unquote(urlsplit(u).path).lower()
            words = "-%s-" % slug(path)
            if (any("-%s-" % c in words for c in ours) and slug(path) not in ours
                    and not NOT_PROJECT.search(path) and not LISTING.search(path)):
                found.append(u)
        if not found:
            raise FetchError("no project pages found for %s; enter the address of a single project page instead" % city)
        return list(dict.fromkeys(found))

    def parse(self, url, html):
        name, locality, about = None, None, None
        for block in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", html, re.S | re.I):
            try:
                data = json.loads(block, strict=False)
            except ValueError:
                continue
            for item in _items(data):
                address = item.get("address")
                if isinstance(address, dict) and re.search(r"Residen|Apartment|RealEstate|Product|Place", str(item.get("@type"))):
                    name = name or item.get("name")
                    locality = locality or address.get("addressLocality")
                    about = about or item.get("description")
        heading = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S | re.I) or re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
        if not isinstance(name, str) or not name.strip():
            name = htmllib.unescape(re.sub(r"<[^>]+>", " ", heading.group(1))) if heading else ""
            name = re.split(r"\s[|\u2013-]\s", " ".join(name.split()))[0]
        if not isinstance(locality, str) or city_key(locality) == city_key(self.city):
            locality = None
        links = media_links(url, html)[:MAX_FILES]
        if not name or not links:
            raise FetchError("no project name or photos found on %s" % url)
        project = Project(self.name, url, name, self.state, self.city, locality or self.locality or "UnknownLocality")
        if isinstance(about, str):
            project.details["about"] = about
        for link in links:
            category, label = classify(link)
            project.add(category, label, link)
        return project


def _items(data):
    if isinstance(data, list):
        for x in data:
            yield from _items(x)
    elif isinstance(data, dict):
        yield data
        yield from _items(data.get("@graph") or [])
