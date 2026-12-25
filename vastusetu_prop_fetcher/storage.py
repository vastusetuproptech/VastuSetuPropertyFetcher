"""Folder layout, per-project project.json and the resume database."""
import hashlib
import json
import math
import os
import platform
import re
import sqlite3
import time
from urllib.parse import unquote, urlsplit

from .geo import city_key, slug

SOURCE_FOLDERS = {"housiey": "Housiey", "magicbricks": "MagicBricks", "proptiger": "PropTiger",
                   "99acres": "99acres", "builder": "Builder"}
RESERVED = {"con", "prn", "aux", "nul"} | {"%s%d" % (n, i) for n in ("com", "lpt") for i in range(1, 10)}
SAME_PROJECT_KM = 3
MARKER = ".vastusetu-data"
NOT_ALLOWED = "not allowed by robots.txt"


def folder_name(text, fallback="Unknown"):
    """'Lodha Camelot' -> 'LodhaCamelot'; safe on Windows and macOS."""
    words = re.findall(r"[^\W_]+", text or "")
    name = "".join(w[0].upper() + w[1:] for w in words)[:60] or fallback
    return name + "_" if name.lower() in RESERVED else name


def write_json(path, data):
    tmp = "%s.%s-%d.tmp" % (path, folder_name(platform.node())[:20], os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: another program is reading the file
            if attempt == 9:
                raise
            time.sleep(0.1)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def prepare_output(path):
    """Check that a data folder can be used, mark it as ours and return its absolute path."""
    path = os.path.expanduser(path.strip().strip('"'))
    if "://" in path:
        raise OSError("connect the shared drive in Finder or File Explorer first, then enter its folder "
                      "(for example /Volumes/Projects or \\\\server\\Projects)")
    if not os.path.isabs(path):
        raise OSError("enter the full path of the data folder, not '%s'" % path)
    path = os.path.abspath(path)
    try:
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, MARKER), "a", encoding="utf-8"):
            pass
    except OSError as exc:
        raise OSError("cannot write to %s: %s" % (path, exc.strerror or exc))
    return path


def _number(value):
    try:
        return float(value) or None
    except (TypeError, ValueError):
        return None


def _distance_km(a, b):
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def remove_empty(folder, top):
    """Remove folder and its parents below top while they are empty."""
    while folder != top:
        try:
            os.rmdir(folder)
        except OSError:
            return
        folder = os.path.dirname(folder)


class Store:
    """Project data goes to root, which may be a network or cloud-synced folder.

    The resume database stays in the local state folder: SQLite is not
    dependable on network drives.
    """

    def __init__(self, root, state):
        self.root = root
        self.check()
        os.makedirs(state, exist_ok=True)
        name = "index-%s.sqlite" % hashlib.sha256(os.path.normcase(root).encode("utf-8")).hexdigest()[:12]
        self.db = sqlite3.connect(os.path.join(state, name), timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS pages (
            url TEXT PRIMARY KEY, site TEXT, name TEXT, city TEXT, locality TEXT, folder TEXT,
            lat REAL, lng REAL, builder TEXT, status TEXT, error TEXT, updated TEXT)""")

    def check(self):
        """Fail if the data folder went away, rather than writing into an unmounted drive's place."""
        if not os.path.isfile(os.path.join(self.root, MARKER)):
            raise OSError("the data folder %s is not reachable; reconnect the drive, then resume" % self.root)

    def page(self, url):
        return self.db.execute("SELECT * FROM pages WHERE url = ?", (url,)).fetchone()

    def record(self, url, site, status, project=None, folder=None, error=None):
        old = self.page(url)
        loc = project.details.get("location", {}) if project else {}
        if project:
            row = (slug(project.name), city_key(project.city), slug(project.locality), folder,
                   _number(loc.get("lat")), _number(loc.get("lng")), project.details.get("builder_name"))
        elif old:
            row = tuple(old[k] for k in ("name", "city", "locality", "folder", "lat", "lng", "builder"))
        else:
            row = (None,) * 7
        with self.db:
            self.db.execute("REPLACE INTO pages VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (url, site) + row + (status, error, time.strftime("%Y-%m-%dT%H:%M:%S")))

    def folder_for(self, project):
        """Reuse the folder of the same project from another site, else make a new one.

        Sites disagree on localities, so the same name within a few km counts as
        the same project. Two pages of one site are always different projects.
        """
        known = self.page(project.url)
        if known and known["folder"]:
            return known["folder"]
        loc = project.details.get("location", {})
        here = (_number(loc.get("lat")), _number(loc.get("lng")))
        rows = self.db.execute("SELECT * FROM pages WHERE name = ? AND city = ? AND folder IS NOT NULL",
                               (slug(project.name), city_key(project.city))).fetchall()
        used = {r["folder"] for r in rows if r["site"] == project.site}
        known_folders = {r["folder"] for r in rows}
        if project.locality == "UnknownLocality" and len(known_folders) == 1 and not used:
            return known_folders.pop()
        for r in rows:
            if r["folder"] in used:
                continue
            there = (r["lat"], r["lng"])
            if None not in here and None not in there:
                same = _distance_km(here, there) <= SAME_PROJECT_KM
            else:
                same = r["locality"] == slug(project.locality)
            if same:
                return r["folder"]
        base = "/".join((folder_name(project.state), folder_name(project.city),
                         folder_name(project.locality), folder_name(project.name)))
        folder, n = base, 2
        while os.path.exists(os.path.join(self.root, folder)):
            # Not in our index: perhaps saved by another computer sharing this drive.
            info = read_json(os.path.join(self.root, folder, "project.json")) or {}
            source = info.get("sources", {}).get(project.site)
            if folder not in known_folders and (source is None or source.get("url") == project.url):
                return folder
            folder, n = "%s-%d" % (base, n), n + 1
        return folder

    def save(self, project, folder, fetch, min_image_bytes=0):
        """Fetch missing files with fetch(url, dest) and update project.json.

        Returns (saved, failures). Files are written exactly as received.
        """
        self.check()
        path = os.path.join(self.root, *folder.split("/"))
        os.makedirs(path, exist_ok=True)
        info_path = os.path.join(path, "project.json")
        info = read_json(info_path) or {"name": project.name, "state": project.state, "city": project.city,
                                        "locality": project.locality, "sources": {}}
        old = info["sources"].get(project.site, {})
        files = [f for f in old.get("files", []) if os.path.exists(os.path.join(path, *f["path"].split("/")))]
        skipped = list(old.get("skipped_small_images", []))
        have = {f["source_url"] for f in files} | set(skipped)
        names = {f["path"].lower() for f in files}
        failures, not_allowed = [], []
        source = {"url": project.url, "locality": project.locality, "details": project.details, "files": files}

        def flush():
            source["collected_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            if skipped:
                source["skipped_small_images"] = skipped
            # Re-read: another computer may have added its own source meanwhile.
            latest = read_json(info_path) or info
            latest["sources"][project.site] = source
            write_json(info_path, latest)

        try:
            for category, label, url in project.files:
                if url in have:
                    continue
                self.check()
                kind, _, sub = category.partition("/")
                source_dir = SOURCE_FOLDERS.get(project.site) or folder_name(project.site)
                # 3D files are grouped by type; their file name carries the source.
                parts = (kind, sub) if kind == "FloorPlan" else (kind, source_dir, sub)
                rel_dir = "/".join(x for x in parts if x)
                os.makedirs(os.path.join(path, *rel_dir.split("/")), exist_ok=True)
                ext = os.path.splitext(unquote(urlsplit(url).path))[1].lower()
                if not re.fullmatch(r"\.[a-z0-9]{2,5}", ext):
                    ext = ".bin"
                n = 1
                while True:
                    rel = "%s/%s-%02d%s" % (rel_dir, (slug(label) or "file")[:60], n, ext)
                    if rel.lower() not in names:
                        break
                    n += 1
                dest = os.path.join(path, *rel.split("/"))
                try:
                    error = fetch(url, dest)
                finally:
                    remove_empty(os.path.dirname(dest), path)
                if error == NOT_ALLOWED:
                    not_allowed.append(url)
                    continue
                if error:
                    failures.append({"source_url": url, "error": error})
                    continue
                size = os.path.getsize(dest)
                have.add(url)
                if kind == "Images" and size < min_image_bytes:
                    os.remove(dest)
                    remove_empty(os.path.dirname(dest), path)
                    skipped.append(url)
                    continue
                names.add(rel.lower())
                with open(dest, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
                files.append({"path": rel, "source_url": url, "bytes": size, "sha256": digest})
        finally:
            if not_allowed:
                source["not_allowed_by_robots"] = not_allowed
            if failures:
                source["failed_files"] = failures
            flush()
        return len(files), failures
