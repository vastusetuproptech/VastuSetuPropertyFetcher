"""Runs a collection: discover, parse, download, record."""
import os
import re
import shutil
import time
from urllib.parse import urlsplit

from .builder import BuilderFinder
from .geo import slug
from .http import Client, FetchError, NotAllowed, SiteBlocked
from .models import add_models
from .other import OtherSite
from .sites import SITES, Project, site_for
from .storage import NOT_ALLOWED, Store, read_json

MIN_IMAGE = 12 * 1024  # smaller pictures on builder and other sites are icons


def log(message):
    print("%s  %s" % (time.strftime("%H:%M:%S"), message), flush=True)


class Collector:
    def __init__(self, root, state, page_delay=2.0, file_delay=0.5, builder=True, refresh=False, should_stop=lambda: False):
        self.store = Store(root, state)
        self.client = Client(page_delay, file_delay, should_stop)
        self.builder = BuilderFinder(self.client) if builder else None
        self.refresh = refresh
        self.blocked = {}
        self.counts = dict(total=0, processed=0, saved=0, already_done=0, failed=0)

    def _save(self, project, folder):
        min_image_bytes = 0
        hosts = SITES[project.site].hosts if project.site in SITES else {urlsplit(f[2]).netloc for f in project.files}
        if project.site not in SITES:
            min_image_bytes = MIN_IMAGE

        denied = []

        def fetch(url, dest):
            try:
                self.client.download(url, dest, hosts)
            except NotAllowed:
                denied.append(url)
                return NOT_ALLOWED
            except FetchError as exc:
                return str(exc)
            except SiteBlocked as exc:
                if project.site in SITES:
                    raise
                return str(exc)

        # Claim the folder first, so a stopped job continues in it.
        self.store.record(project.url, project.site, "partial", project, folder)
        saved, failures = self.store.save(project, folder, fetch, min_image_bytes)
        self.store.record(project.url, project.site, "partial" if failures else "done", project, folder,
                          failures[0]["error"] if failures else None)
        log("  %-11s %d files%s -> %s" % (project.site, saved, ", %d failed" % len(failures) if failures else "", folder))
        if denied:
            log("  %-11s %d files left out: %s does not allow automated downloads of them"
                % (project.site, len(denied), urlsplit(denied[0]).netloc))
        return not failures

    def collect(self, site, url, locality=None, builder_url=None):
        """Process one portal page. Returns 'saved', 'already_done', 'failed' or 'filtered'."""
        row = self.store.page(url)
        result = "saved"
        if row and row["status"] == "done" and not self.refresh:
            result, folder = "already_done", row["folder"]
        else:
            try:
                page = self.client.page(url, site.hosts).decode("utf-8", "replace")
                project = site.parse(url, page)
                add_models(project, url, page, site.hosts)
                if locality and slug(locality) not in slug(project.locality):
                    return "filtered"
                log("%s, %s, %s" % (project.name, project.locality, project.city))
                folder = self.store.folder_for(project)
                if not self._save(project, folder):
                    result = "failed"
            except FetchError as exc:
                log("  failed: %s" % exc)
                self.store.record(url, site.name, "failed", error=str(exc))
                return "failed"
        if self.builder:
            self._collect_builder(folder, self.store.page(url)["builder"], builder_url)
        return result

    def _collect_builder(self, folder, builder_name, page_url=None):
        info = read_json(os.path.join(self.store.root, *folder.split("/"), "project.json"))
        if not info:
            return
        previous = info["sources"].get("builder")
        if previous and not previous.get("failed_files") and not self.refresh and not page_url:
            return
        if not page_url and previous:
            page_url = previous["url"]
        if not page_url and (not builder_name or builder_name in self.blocked):
            return
        try:
            found = self.builder.collect(info["name"], builder_name or "", info["state"], info["city"],
                                         info["locality"], page_url)
            if found:
                self._save(found, folder)
            else:
                log("  builder     no confident match for %s" % (builder_name or "this project"))
        except SiteBlocked as exc:
            self.blocked[builder_name] = str(exc)
            log("  builder     skipped: %s" % exc)
        except FetchError as exc:
            log("  builder     failed: %s" % exc)

    def run(self, cities, sites, locality=None, limit=None, progress=lambda **k: None):
        """Collect every project of the cities from the site objects. Returns a list of warnings."""
        counts = self.counts
        warnings = []
        for site in sites:
            try:
                for city in cities:
                    try:
                        urls = site.discover(self.client, city, locality)
                    except FetchError as exc:
                        warnings.append("%s %s: %s" % (site.name, city, exc))
                        log(warnings[-1])
                        continue
                    log("%s: %d project pages listed for %s" % (site.name, len(urls), city))
                    counts["total"] += min(len(urls), limit or len(urls))
                    kept = 0
                    for url in urls:
                        if limit and kept >= limit:
                            break
                        progress(current=url, **counts)
                        result = self.collect(site, url, locality)
                        if result == "filtered":
                            continue
                        kept += 1
                        counts[result] += 1
                        counts["processed"] += 1
                    progress(current="", **counts)
            except SiteBlocked as exc:
                warnings.append("%s skipped: %s" % (site.name, exc))
                log(warnings[-1])
        return warnings

    def collect_url(self, url, builder_url=None, state=None, city=None, locality=None):
        site = site_for(url)
        if site:
            url = url.split("?")[0].split("#")[0].rstrip("/")
        elif state and city:
            site = OtherSite(url, state, city, locality)
            url = site.url
        else:
            raise FetchError("this website needs --state and --city as well: %s" % url)
        return self.collect(site, url, builder_url=builder_url)

    def import_page(self, path, site, state, city, locality, name):
        """File a page the user saved from their own browser ("Web page, complete")."""
        with open(path, encoding="utf-8", errors="replace") as fh:
            page = fh.read()
        saved_from = re.search(r"saved from url=\(\d+\)(\S+)", page)
        title = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
        url = saved_from.group(1) if saved_from else "import:" + os.path.basename(path)
        project = Project(site, url, name, state, city, locality,
                          {"title": title.group(1).strip() if title else ""})
        stem = os.path.splitext(os.path.abspath(path))[0]
        folder = next((stem + s for s in ("_files", ".files", " Files") if os.path.isdir(stem + s)), None)
        if not folder:
            raise FetchError("no '%s_files' folder next to the page; save it as 'Web page, complete'"
                             % os.path.basename(stem))
        for entry in sorted(os.listdir(folder)):
            full = os.path.join(folder, entry)
            kind = file_type(full) if os.path.isfile(full) else None
            if kind == "pdf":
                project.add("Documents", "document", full)
            elif kind and not re.search(r"logo|icon|sprite", entry, re.I):
                project.add("Images/Photos", "photo", full)
        target = self.store.folder_for(project)
        saved, _ = self.store.save(project, target, lambda src, dest: shutil.copyfile(src, dest) and None, MIN_IMAGE)
        self.store.record(url, site, "done", project, target)
        log("  %-11s %d files -> %s" % (site, saved, target))
        return saved


def file_type(path):
    with open(path, "rb") as fh:
        head = fh.read(16)
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith((b"\xff\xd8\xff", b"\x89PNG")) or head[8:12] == b"WEBP" or head[4:12] == b"ftypavif":
        return "image"
    return None
