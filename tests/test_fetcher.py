import json
import os
import tempfile
import time
import threading
import unittest
import urllib.error
import urllib.request

from vastusetu_prop_fetcher.builder import match_page, media_links, site_of
from vastusetu_prop_fetcher.collector import Collector
from vastusetu_prop_fetcher.http import FetchError, Robots, SiteBlocked, Stopped
from vastusetu_prop_fetcher.jobs import Job, active_job
from vastusetu_prop_fetcher.models import add_models
from vastusetu_prop_fetcher.other import OtherSite
from vastusetu_prop_fetcher.sites import SITES, Project, site_for, sitemap_urls
from vastusetu_prop_fetcher.ui import make_server, options_from
from vastusetu_prop_fetcher.storage import MARKER, NOT_ALLOWED, Store, folder_name, prepare_output


def project(site="housiey", url="u1", name="Lodha Camelot", locality="Kharadi", lat=18.5637, lng=73.9636, files=()):
    return Project(site, url, name, "Maharashtra", "Pune", locality, {"location": {"lat": lat, "lng": lng}}, list(files))


def fake_fetch(url, dest):
    with open(dest, "wb") as fh:
        fh.write(url.encode())


class RobotsTest(unittest.TestCase):
    def test_longest_rule_wins_across_blank_lines(self):
        r = Robots("User-agent: *\nAllow: /\n\nContent-Signal: x\n\nDisallow: /api/\nDisallow: /*proptype=\nDisallow: /end$\n"
                   "\nUser-agent: Bad\nDisallow: /")
        self.assertTrue(r.allowed("/projects/a"))
        for path in ("/api/x", "/list?proptype=2", "/end"):
            self.assertFalse(r.allowed(path), path)
        self.assertTrue(r.allowed("/end/more"))

    def test_own_agent_group(self):
        self.assertFalse(Robots("User-agent: *\nAllow: /\nUser-agent: PropertyFetcher\nDisallow: /").allowed("/x"))


class SitesTest(unittest.TestCase):
    def test_sitemap(self):
        self.assertEqual(sitemap_urls(b"<loc> https://a/1 </loc><loc>https://a/1</loc><loc>https://a/2?x&amp;y</loc>"),
                         ["https://a/1", "https://a/2?x&y"])

    def test_housiey(self):
        data = {"project": [{"project_name": "Test One", "about": "$1b", "builder_name": "B"}],
                "location": [{"state": "Maharashtra", "city": "Pune", "locality": "Kharadi"}],
                "sellerInfo": [{"name": "Private Person", "phone": "0000000000"}],
                "images": [{"img": "admin/a.webp"}, {"img": "admin/plan.webp"}], "floor_plan": [{"img": "admin/plan.webp"}],
                "brocher": "admin/b.pdf"}
        stream = '1b:T6,h\u00e9llo9:["projectData":%s]' % json.dumps(data)
        stream = stream.replace('["projectData"', '[{"projectData"')
        html = 'self.__next_f.push([1,%s])' % json.dumps(stream)
        p = SITES["housiey"].parse("https://housiey.com/projects/x", html)
        self.assertEqual(p.details["about"], "h\u00e9llo")
        self.assertEqual([f[0] for f in p.files], ["Images/FloorPlans", "Images/Photos", "Documents"])
        self.assertNotIn("Private Person", json.dumps(p.details))

    def test_magicbricks_excludes_other_projects_and_resized_copies(self):
        base = "https://img.staticmb.com/mbimages/project/"
        state = {"projectDetailData": {"prjMobileBean": {"psmId": "5440451", "infoBean": {
            "projectName": "Lodha Camelot", "cityName": "Pune", "localityName": "Wagholi"}}}, "imgs": [
            base + "Photo_h310_w462/2025/Project-Photo-1-X-Pune-5440451_4_1_310_462.jpg",
            base + "2025/Project-Photo-1-X-Pune-5440451_4_1.jpg", base + "2025/Floor-Plan-2-X-Pune-5440451_6_1.jpg",
            base + "2025/Project-Photo-1-Other-Pune-9999999_4_1.jpg"]}
        html = "window.SERVER_PRELOADED_STATE_ = " + json.dumps(state).replace("/", "\\u002F")
        p = SITES["magicbricks"].parse("https://www.magicbricks.com/x-pdpid-4d4235343430343531", html)
        self.assertEqual(p.state, "Maharashtra")
        self.assertEqual([f[2] for f in p.files], [base + "2025/Floor-Plan-2-X-Pune-5440451_6_1.jpg",
                                                  base + "2025/Project-Photo-1-X-Pune-5440451_4_1.jpg"])

    def test_proptiger(self):
        data = {"name": "Flamante", "reraRegistrationNumber": "P1", "launchDate": 1688668200000, "brochureUrl": "2/1/b.pdf",
                "locality": {"label": "Kharadi", "images": [{"imageTypeId": 15, "absolutePath": "https://im.proptiger.com/road.jpeg"}],
                             "suburb": {"city": {"label": "Pune"}}},
                "images": [{"imageTypeId": 6, "absolutePath": "https://im.proptiger.com/a.jpeg"}],
                "properties": [{"unitName": "2BHK", "images": [{"imageTypeId": 12, "absolutePath": "2/u.jpeg"}]}]}
        html = 'self.__next_f.push([1,%s])' % json.dumps('{"ok":true,"project":%s}' % json.dumps(data, separators=(",", ":")))
        p = SITES["proptiger"].parse("https://www.proptiger.com/pune/kharadi/x-1", html)
        self.assertEqual((p.state, p.city, p.locality), ("Maharashtra", "Pune", "Kharadi"))
        self.assertEqual(p.files, [("Images/Photos", "photo", "https://im.proptiger.com/a.jpeg"),
                                   ("Images/UnitPlans", "unit-plan", "https://im.proptiger.com/2/u.jpeg"),
                                   ("Documents", "brochure", "https://im.proptiger.com/2/1/b.pdf")])

    def test_other_site(self):
        site = OtherSite("http://www.example.com/projects/green-park", "Maharashtra", "Pune")
        self.assertEqual(site.discover(None, "Pune"), ["https://www.example.com/projects/green-park"])
        p = site.parse(site.url, '<h1>Green <b>Park</b></h1><img src="/up/hero.jpg"><img src="/logo.png">')
        self.assertEqual((p.name, p.locality, p.files[0][2]), ("Green Park", "UnknownLocality", "https://www.example.com/up/hero.jpg"))
        for bad in ("localhost", "https://127.0.0.1/x", "ftp://example.com", "www.99acres.com", "housiey.com"):
            with self.assertRaises(FetchError):
                OtherSite(bad, "Maharashtra", "Pune")

    def test_changed_layout_is_reported(self):
        for name, url in (("housiey", "https://housiey.com/projects/x"), ("magicbricks", "https://www.magicbricks.com/x-pdpid-4d42"),
                          ("proptiger", "https://www.proptiger.com/a/b/c-1")):
            with self.assertRaises(FetchError):
                SITES[name].parse(url, "<html></html>")

    def test_99acres_is_not_scraped(self):
        with self.assertRaises(SiteBlocked):
            SITES["99acres"].discover(None, "Pune")
        self.assertIsNone(site_for("https://evil-housiey.com/projects/x"))


class BuilderTest(unittest.TestCase):
    base = "https://b.com/projects/residential-property-in-pune/"

    def match(self, *leaves, name="Lodha Camelot"):
        urls = [u if u.startswith("https") else self.base + u for u in leaves]
        return match_page(urls, name, "Lodha Group", "Pune", "Wagholi")

    def test_match(self):
        self.assertEqual(self.match("lodha-belmondo", "lodha-camelot-kharadi"), self.base + "lodha-camelot-kharadi")

    def test_rejects_doubtful_pages(self):
        self.assertIsNone(self.match("lodha-camelot-phase-2", "lodha-camelot-royale-heights", "https://b.com/blogs/lodha-camelot",
                                     "https://b.com/mumbai/lodha-camelot"))
        self.assertIsNone(self.match("lodha-group", name="Lodha"))

    def test_site_of(self):
        b = {"Tata": "x", "Tata Housing": "y"}
        self.assertEqual(site_of("Tata Housing Ltd", b), "y")
        self.assertIsNone(site_of("Tatami Homes", b))

    def test_media_links(self):
        page = ('<img src="/styles/webp/a.jpg.webp?itok=1"><a href="/files/a.jpg"></a><img src="/logo.png">'
                '<img src="/_next/image?url=%2Fimg%2Fb.png&amp;w=640"><img src="http://127.0.0.1/c.png">'
                '<a href="https://cdn.b.com/E Brochure.pdf"></a>')
        self.assertEqual(media_links("https://b.com/p", page),
                         ["https://b.com/files/a.jpg", "https://b.com/img/b.png", "https://cdn.b.com/E%20Brochure.pdf"])


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = os.path.join(tmp.name, "state")
        self.root = prepare_output(os.path.join(tmp.name, "data"))
        self.store = Store(self.root, self.state)
        self.addCleanup(self.store.db.close)

    def add(self, p):
        folder = self.store.folder_for(p)
        result = self.store.save(p, folder, fake_fetch)
        self.store.record(p.url, p.site, "done", p, folder)
        return folder, result

    def test_names(self):
        self.assertEqual(folder_name("Lodha Camelot"), "LodhaCamelot")
        self.assertEqual(folder_name("../../etc"), "Etc")
        self.assertEqual(folder_name("con"), "Con_")
        self.assertEqual(folder_name("***"), "Unknown")

    def test_layout_and_sources_share_a_folder(self):
        folder, _ = self.add(project(files=[("Images/Photos", "photo", "https://x/a.webp"), ("Documents", "brochure", "https://x/b.pdf")]))
        self.assertEqual(folder, "Maharashtra/Pune/Kharadi/LodhaCamelot")
        path = os.path.join(self.root, folder)
        self.assertTrue(os.path.exists(os.path.join(path, "Images", "Housiey", "Photos", "photo-01.webp")))
        self.assertTrue(os.path.exists(os.path.join(path, "Documents", "Housiey", "brochure-01.pdf")))
        other, _ = self.add(project("magicbricks", "u2", locality="Wagholi", lat=18.5675, lng=73.9682,
                                    files=[("Images/Photos", "photo", "https://y/a.jpg")]))
        self.assertEqual(other, folder)
        with open(os.path.join(path, "project.json"), encoding="utf-8") as fh:
            self.assertEqual(set(json.load(fh)["sources"]), {"housiey", "magicbricks"})

    def test_namesakes_stay_apart(self):
        first, _ = self.add(project())
        self.assertNotEqual(first, self.add(project("magicbricks", "u2", lat=18.70))[0])
        self.assertNotEqual(first, self.add(project("housiey", "u3"))[0])

    def test_unknown_locality_joins_the_only_match(self):
        first, _ = self.add(project())
        self.assertEqual(self.add(project("example.com", "u2", locality="UnknownLocality", lat=None))[0], first)

    def test_resume_and_failures(self):
        files = [("Images/Photos", "photo", "https://x/%s.jpg" % n) for n in "abc"]
        p = project(files=files)
        folder = self.store.folder_for(p)

        def flaky(url, dest):
            if "b" in url:
                return "HTTP 500"
            if "c" in url:
                return NOT_ALLOWED
            return fake_fetch(url, dest)
        saved, failures = self.store.save(p, folder, flaky)
        self.assertEqual((saved, len(failures)), (1, 1))
        self.assertEqual(os.listdir(os.path.join(self.root, folder, "Images", "Housiey", "Photos")), ["photo-01.jpg"])
        calls = []
        self.store.save(p, folder, lambda u, d: calls.append(u) or fake_fetch(u, d))
        self.assertEqual(calls, ["https://x/b.jpg", "https://x/c.jpg"])

    def test_3d_floor_plans_have_their_own_folder(self):
        p = project("builder")
        add_models(p, "https://b.com/p", '<a href="/m/2BHK.glb?v=1">x</a>"https:\\u002F\\u002Fb.com\\u002Fa.skp"'
                   '<a href="https://elsewhere.com/x.obj"></a><iframe src="https://my.matterport.com/show/?m=1"></iframe>', {"b.com"})
        folder, _ = self.add(p)
        base = os.path.join(self.root, folder, "FloorPlan")
        self.assertEqual(sorted(os.listdir(base)), ["GLB", "SKP"])
        self.assertEqual(os.listdir(os.path.join(base, "GLB")), ["builder-3d-floor-plan-01.glb"])
        self.assertEqual(p.details["online_3d_views"], ["https://my.matterport.com/show/?m=1"])

    def test_two_computers_share_a_folder(self):
        folder, _ = self.add(project(files=[("Images/Photos", "photo", "https://x/a.jpg")]))
        other = Store(self.root, os.path.join(self.root, "..", "state2"))
        self.addCleanup(other.db.close)
        self.assertEqual(other.folder_for(project()), folder)
        self.assertEqual(other.folder_for(project("proptiger", "p1")), folder)
        self.assertNotEqual(other.folder_for(project(url="different")), folder)
        calls = []
        other.save(project(files=[("Images/Photos", "photo", "https://x/a.jpg")]), folder, lambda u, d: calls.append(u))
        self.assertEqual(calls, [])

    def test_disconnected_drive_stops_the_job(self):
        os.remove(os.path.join(self.root, MARKER))
        with self.assertRaises(OSError):
            self.store.save(project(), "A/B/C/D", fake_fetch)
        self.assertFalse(os.path.exists(os.path.join(self.root, "A")))
        for bad in ("smb://server/share", "relative/path"):
            with self.assertRaises(OSError):
                prepare_output(bad)

    def test_stopped_project_keeps_its_folder_and_leaves_no_empty_ones(self):
        c = Collector(self.root, self.state, builder=False)
        self.addCleanup(c.store.db.close)
        p = project(files=[("Images/Photos", "photo", "https://resources.housiey.com/a.jpg")])

        def stop(*args):
            raise Stopped()
        c.client.download = stop
        folder = c.store.folder_for(p)
        with self.assertRaises(Stopped):
            c._save(p, folder)
        self.assertEqual(c.store.folder_for(p), folder)
        self.assertEqual(os.listdir(os.path.join(self.root, folder)), ["project.json"])

    def test_import_saved_page(self):
        page = os.path.join(self.root, "p.html")
        os.mkdir(os.path.join(self.root, "p_files"))
        with open(page, "w") as fh:
            fh.write("<title>T</title>")
        for name, data in (("a.jpg", b"\xff\xd8\xff" + b"0" * 20000), ("tiny.jpg", b"\xff\xd8\xff"), ("b.pdf", b"%PDF-1"), ("x.js", b"js")):
            with open(os.path.join(self.root, "p_files", name), "wb") as fh:
                fh.write(data)
        c = Collector(self.root, self.state, builder=False)
        self.addCleanup(c.store.db.close)
        c.import_page(page, "99acres", "Maharashtra", "Pune", "Kharadi", "My Project")
        base = os.path.join(self.root, "Maharashtra", "Pune", "Kharadi", "MyProject")
        self.assertEqual(os.listdir(os.path.join(base, "Images", "99acres", "Photos")), ["photo-01.jpg"])
        self.assertEqual(os.listdir(os.path.join(base, "Documents", "99acres")), ["document-01.pdf"])


class JobTest(unittest.TestCase):
    def test_interrupted_job_is_not_active(self):
        with tempfile.TemporaryDirectory() as root:
            job = Job.create(root, {})
            self.assertEqual(active_job(root).id, job.id)
            job.data["heartbeat"] = time.time() - 3600
            self.assertEqual(job.state, "interrupted")


class UiTest(unittest.TestCase):
    def test_requests_need_token_and_local_host(self):
        with tempfile.TemporaryDirectory() as root:
            server = make_server(root, "/tmp/</script>")
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base = "http://127.0.0.1:%d" % server.server_port
            try:
                self.assertIn(b"VastuSetuPropFetcher", urllib.request.urlopen(base + "/").read())
                for req in (urllib.request.Request(base + "/start", b"{}"),
                            urllib.request.Request(base + "/", headers={"Host": "evil.example"})):
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        urllib.request.urlopen(req)
                    self.assertEqual(caught.exception.code, 403)
                    caught.exception.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_options(self):
        self.assertIn("Pune", options_from({"state": "maharashtra", "sites": ["housiey"], "output": "/x"})["cities"])
        with self.assertRaises(FetchError):
            options_from({"state": "Maharashtra", "city": "Pune", "sites": [], "output": "/x"})


if __name__ == "__main__":
    unittest.main()
