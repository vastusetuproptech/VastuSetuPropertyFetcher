"""Polite HTTP client: honours robots.txt, paces requests and never evades blocks."""
import os
import re
import time
from urllib.parse import urlsplit

import requests

from . import __version__

AGENT = "PropertyFetcher"
MAX_FILE = 200 * 1024 * 1024
RETRY_STATUS = {429, 500, 502, 503, 504}


class FetchError(Exception):
    """One page or file could not be fetched."""


class NotAllowed(FetchError):
    """robots.txt asks automated programs not to fetch this address."""


class SiteBlocked(Exception):
    """The site refuses automated access; stop using it for this run."""


class Stopped(Exception):
    """The user asked the job to stop."""


class Robots:
    """Google-style matching (longest rule wins, * and $ wildcards).

    urllib.robotparser is not used: it takes the first match and ends a group
    at a blank line, so it would wrongly permit paths these sites disallow.
    """

    def __init__(self, text, agent=AGENT):
        groups, agents, in_rules = {}, [], False
        for line in text.splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if not sep:
                continue
            if key == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
                groups.setdefault(value.lower(), [])
            elif key in ("allow", "disallow"):
                in_rules = True
                if value:
                    for name in agents:
                        groups[name].append((key == "allow", value))
        self.sitemaps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", text)
        self.rules = groups.get(agent.lower(), groups.get("*", []))

    def allowed(self, path):
        best = (-1, True)
        for allow, pattern in self.rules:
            regex = re.escape(pattern).replace(r"\*", ".*")
            if regex.endswith(r"\$"):
                regex = regex[:-2] + "$"
            if re.match(regex, path):
                best = max(best, (len(pattern), allow))
        return best[1]


class Client:
    def __init__(self, page_delay=2.0, file_delay=0.5, should_stop=lambda: False):
        self.page_delay = page_delay
        self.file_delay = file_delay
        self.should_stop = should_stop
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "%s/%s" % (AGENT, __version__)
        self._robots = {}
        self._last = {}

    def sleep(self, seconds):
        end = time.monotonic() + seconds
        while True:
            if self.should_stop():
                raise Stopped()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(left, 0.5))

    def _pace(self, host, delay):
        self.sleep(max(0, self._last.get(host, float("-inf")) + delay - time.monotonic()))
        self._last[host] = time.monotonic()

    def robots(self, host, media=False):
        if host not in self._robots:
            try:
                r = self.session.get("https://%s/robots.txt" % host, timeout=30)
            except requests.RequestException as exc:
                raise FetchError("could not read robots.txt for %s: %s" % (host, exc))
            # File hosts such as S3 answer 403 when no robots.txt exists; on a site it means "keep out".
            if r.status_code == 429 or (r.status_code in (401, 403) and not media):
                raise SiteBlocked("%s refuses automated access (HTTP %s)" % (host, r.status_code))
            if r.status_code >= 500:
                raise FetchError("robots.txt for %s returned HTTP %s" % (host, r.status_code))
            self._robots[host] = Robots(r.text if r.ok else "")
        return self._robots[host]

    def _check_robots(self, url, media):
        parts = urlsplit(url)
        path = parts.path + ("?" + parts.query if parts.query else "")
        if not self.robots(parts.netloc, media).allowed(path or "/"):
            raise NotAllowed("robots.txt disallows %s" % url)

    def _get(self, url, delay, hosts, media=False):
        if urlsplit(url).scheme != "https" or urlsplit(url).netloc not in hosts:
            raise FetchError("unexpected address: %s" % url)
        self._check_robots(url, media)
        error = ""
        for attempt in range(4):
            self._pace(urlsplit(url).netloc, delay)
            wait = 5 * 2 ** attempt
            try:
                r = self.session.get(url, timeout=60, stream=True)
            except requests.RequestException as exc:
                error = str(exc)
            else:
                if urlsplit(r.url).netloc not in hosts:
                    r.close()
                    raise FetchError("redirected to unexpected host: %s" % r.url)
                if r.status_code not in RETRY_STATUS:
                    return r
                error = "HTTP %s" % r.status_code
                if r.headers.get("Retry-After", "").isdigit():
                    wait = min(int(r.headers["Retry-After"]), 600)
                r.close()
                if r.status_code == 429 and attempt == 3:
                    raise SiteBlocked("%s is rate limiting; try later with a larger --delay" % urlsplit(url).netloc)
            if attempt < 3:
                self.sleep(wait)
        raise FetchError("%s (%s)" % (error, url))

    def page(self, url, hosts):
        """Return the body of an HTML/XML page as bytes."""
        with self._get(url, self.page_delay, hosts) as r:
            if r.status_code in (401, 403):
                raise SiteBlocked("%s refused the request (HTTP %s)" % (urlsplit(url).netloc, r.status_code))
            if r.status_code != 200:
                raise FetchError("HTTP %s (%s)" % (r.status_code, url))
            try:
                return r.content
            except requests.RequestException as exc:
                raise FetchError("%s (%s)" % (exc, url))

    def download(self, url, dest, hosts):
        """Stream a file to dest, unmodified. Returns its size in bytes."""
        part = dest + ".part"
        try:
            with self._get(url, self.file_delay, hosts, media=True) as r:
                if r.status_code != 200:
                    raise FetchError("HTTP %s (%s)" % (r.status_code, url))
                if "text/html" in r.headers.get("Content-Type", ""):
                    raise FetchError("got a web page instead of a file (%s)" % url)
                size = 0
                with open(part, "wb") as fh:
                    for chunk in r.iter_content(65536):
                        if self.should_stop():
                            raise Stopped()
                        size += len(chunk)
                        if size > MAX_FILE:
                            raise FetchError("file is larger than %d MB (%s)" % (MAX_FILE >> 20, url))
                        fh.write(chunk)
            if not size:
                raise FetchError("empty file (%s)" % url)
            os.replace(part, dest)
            return size
        except requests.RequestException as exc:
            raise FetchError("%s (%s)" % (exc, url))
        finally:
            if os.path.exists(part):
                os.remove(part)
