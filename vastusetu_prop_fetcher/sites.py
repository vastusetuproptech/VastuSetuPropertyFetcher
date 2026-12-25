"""Site adapters: discover project URLs for a city and parse a project page."""
import gzip
import json
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from .geo import city_key, slug, state_of
from .http import FetchError, SiteBlocked


@dataclass
class Project:
    site: str
    url: str
    name: str
    state: str
    city: str
    locality: str
    details: dict = field(default_factory=dict)
    files: list = field(default_factory=list)  # (category, label, url)

    def add(self, category, label, url):
        if url and all(url != f[2] for f in self.files):
            self.files.append((category, label, url))


def sitemap_urls(xml):
    if xml[:2] == b"\x1f\x8b":
        xml = gzip.decompress(xml)
    found = re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml.decode("utf-8", "replace"))
    return list(dict.fromkeys(u.replace("&amp;", "&") for u in found))


def next_data(html, marker):
    """Read the data stream of a Next.js page: (stream, JSON value that follows marker)."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', html, re.S)
    stream = "".join(json.loads('"%s"' % c) for c in chunks)
    return stream, json.JSONDecoder().raw_decode(stream[stream.index(marker) + len(marker):])[0]


def resolve(stream, value):
    """Long strings are stored apart as `id:T<hex byte length>,text` and referenced as `$id`."""
    if isinstance(value, str) and re.fullmatch(r"\$[0-9a-f]+", value):
        m = re.search(r"(?:^|[^0-9a-f])%s:T([0-9a-f]+)," % value[1:], stream)
        if not m:
            return None
        return stream[m.end():].encode("utf-8")[:int(m.group(1), 16)].decode("utf-8", "ignore")
    return value


class Housiey:
    name = "housiey"
    domain = "housiey.com"
    hosts = {"housiey.com", "www.housiey.com", "resources.housiey.com"}
    media = "https://resources.housiey.com/"

    def discover(self, client, city, locality=None):
        for sitemap in sitemap_urls(client.page("https://housiey.com/sitemap-index.xml", self.hosts)):
            m = re.search(r"/projects-([a-z-]+)\.xml$", sitemap)
            if m and city_key(m.group(1)) == city_key(city):
                return [u for u in sitemap_urls(client.page(sitemap, self.hosts)) if "/projects/" in u]
        return []

    def parse(self, url, html):
        try:
            stream, data = next_data(html, '"projectData":')
            info, place = data["project"][0], data["location"][0]
            name, city = info["project_name"], place["city"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise FetchError("page layout not recognised (%r): %s" % (exc, url))

        project = Project(self.name, url, name, place.get("state") or state_of(city) or "UnknownState",
                          city, place.get("locality") or "UnknownLocality")
        # Seller contacts, staff ids and shared stock artwork are left out on purpose.
        keep = ("project_main_heading", "project_desc", "land_parcel", "no_of_towers", "no_of_floors", "config",
                "target_possession", "rera_possession", "area_range_min", "area_range_max", "overall_price_range",
                "availability_status", "builder_name", "builder_established_year", "litigation_exist", "updated_at")
        d = {k: info.get(k) for k in keep if info.get(k) not in (None, "")}
        d["about"] = resolve(stream, info.get("about"))
        d["location"] = {k: place.get(k) for k in ("sub_locality", "street", "highlights", "lat", "lng") if place.get(k)}
        d["amenities"] = [a.get("name") for k in ("int_amenities", "ext_amenities") for a in data.get(k) or []]
        d["pros"] = [resolve(stream, x.get("tag")) for x in data.get("pros") or []]
        d["cons"] = [resolve(stream, x.get("tag")) for x in data.get("cons") or []]
        names = {c.get("config_id"): c.get("config_name") for c in data.get("configs") or []}
        units = [u for group in data.get("configs_details") or [] for u in group]
        d["units"] = [{"type": names.get(u.get("config_id")), "carpet_area_sqft": u.get("carpet_area"),
                       "price_inr": u.get("price"), "parking": u.get("parking"),
                       "availability": u.get("availability_status")} for u in units]
        d["payment_schemes"] = [{"name": s.get("scheme_name"), "description": s.get("description")}
                                for s in data.get("schemes") or []]
        d["rera"] = [{"number": r.get("rera_no"), "link": r.get("rera_link")} for r in data.get("rera_details") or []]
        d["litigation"] = data.get("litigation_details") or []
        d["videos"] = ["https://youtu.be/%s" % v["video"] for v in data.get("project_videos") or [] if v.get("video")]
        d["virtual_tour"] = data.get("tour_video")
        project.details = {k: v for k, v in d.items() if v not in (None, "", [], {})}

        def add(category, label, path):
            if path:
                project.add(category, label, urljoin(self.media, path))

        # Plans first: the same picture may be repeated in the photo gallery.
        for x in data.get("master_plan") or []:
            add("Images/MasterPlans", "master-plan", x.get("img"))
        for x in data.get("floor_plan") or []:
            add("Images/FloorPlans", "floor-plan", x.get("img"))
        for u in units:
            add("Images/UnitPlans", "%s-%s-sqft" % (names.get(u.get("config_id")) or "unit", u.get("carpet_area")),
                u.get("unit_plan_img"))
        for x in data.get("images") or []:
            add("Images/Photos", "photo", x.get("img"))
        for key, label in (("brocher", "brochure"), ("price_sheet", "price-sheet"), ("plan_kit", "plan-kit"),
                           ("payment_schedule", "payment-schedule")):
            add("Documents", label, data.get(key))
        for r in data.get("rera_details") or []:
            add("Documents", "rera-qr", r.get("rera_qr_image"))
        for record in data.get("legal_doc_records") or []:
            for doc in record.get("documents") or []:
                add("Documents/Legal", doc.get("doc_title") or doc.get("doc_category_name") or "legal", doc.get("doc_url"))
        return project


class MagicBricks:
    name = "magicbricks"
    domain = "magicbricks.com"
    hosts = {"www.magicbricks.com", "magicbricks.com", "img.staticmb.com"}
    index = "https://www.magicbricks.com/sitemap_index.xml"
    categories = {"Floor-Plan": "Images/FloorPlans", "Master-Plan": "Images/MasterPlans",
                  "Site-Photos": "Images/SitePhotos", "Site-Plan": "Images/MasterPlans"}

    def discover(self, client, city, locality=None):
        key = city_key(city)
        named, other = [], []
        for u in sitemap_urls(client.page(self.index, self.hosts)):
            m = re.search(r"/pdp_([A-Za-z_]+?)_?\d*\.xml", u)
            if m and city_key(m.group(1)) == key:
                named.append(u)
            elif m and m.group(1) == "otherCities":
                other.append(u)
        urls = []
        for sitemap in named or other:
            for u in sitemap_urls(client.page(sitemap, self.hosts)):
                m = re.search(r"/([^/]+)-pdpid-[0-9a-f]+$", u)
                if not m or (not named and not m.group(1).endswith("-" + key)):
                    continue
                if locality and "-%s-" % slug(locality) not in m.group(1) + "-":
                    continue
                urls.append(u)
        return list(dict.fromkeys(urls))

    def parse(self, url, html):
        m = re.search(r"-pdpid-([0-9a-f]+)", url)
        try:
            pid = re.sub(r"\D", "", bytes.fromhex(m.group(1)).decode("ascii"))
            start = html.index("{", html.index("window.SERVER_PRELOADED_STATE_"))
            state = json.JSONDecoder().raw_decode(html[start:])[0]
            bean = state["projectDetailData"]["prjMobileBean"]
            if str(bean["psmId"]) != pid:
                raise ValueError("page is for project %s" % bean["psmId"])
            info, detail = bean["infoBean"], bean.get("detailBean") or {}
            name, city = info["projectName"], info["cityName"]
        except (AttributeError, ValueError, KeyError, TypeError) as exc:
            raise FetchError("page layout not recognised (%r): %s" % (exc, url))
        project = Project(self.name, url, name, detail.get("stateDesc") or state_of(city) or "UnknownState", city,
                          info.get("localityName") or "UnknownLocality")
        developer = bean.get("projectDeveloperList") or {}
        d = {
            "about": (bean.get("projectDescription") or {}).get("fullDesc"),
            "builder_name": info.get("devName") or developer.get("developerName"),
            "overall_price_range": info.get("price"),
            "location": {k: v for k, v in (("street", detail.get("fullAddress")), ("pincode", detail.get("pincode")),
                                           ("lat", info.get("psmLatitude")), ("lng", info.get("psmLongitude"))) if v},
            "amenities": [x.get("amenityName") for x in bean.get("amenitiesList") or []
                          if x.get("isExists") == "true"],
            "rera": [{"number": n} for n in detail.get("reraIdList") or []],
        }
        for key, src in (("status", "status"), ("config", "prjConfig"), ("no_of_towers", "towers"),
                         ("no_of_units", "units"), ("launch_date", "launchDate"),
                         ("target_possession", "possessionByDate"), ("specifications", "specifications"),
                         ("advantages", "projectAdvantages")):
            d[key] = detail.get(src)
        project.details = {k: v for k, v in d.items() if v not in (None, "", [], {})}

        # File names contain the project id, which excludes the "similar projects" images.
        best = {}
        text = html.replace("\\u002F", "/").replace("\\/", "/")
        pattern = r"https://img\.staticmb\.com/mbimages/project/[^\s\"'<>\\)?]+?\.(?:jpe?g|png|webp)"
        for u in re.findall(pattern, text, re.I):
            f = re.search(r"/([A-Za-z-]+?)-(\d+)-[^/]*-%s_" % pid, u)
            if f:
                k = (f.group(1), int(f.group(2)))
                resized = "/Photo_h" in u
                if k not in best or (best[k][0] and not resized):
                    best[k] = (resized, u)
        for (kind, _), (_, u) in sorted(best.items()):
            project.add(self.categories.get(kind, "Images/Photos"), slug(kind), u)
        return project


class PropTiger:
    name = "proptiger"
    domain = "proptiger.com"
    hosts = {"www.proptiger.com", "proptiger.com", "im.proptiger.com"}
    media = "https://im.proptiger.com/"
    # image type id -> (category, label); anything else is a photo
    kinds = {2: ("Images/FloorPlans", "cluster-plan"), 3: ("Images/SitePhotos", "construction"),
             5: ("Images/MasterPlans", "location-plan"), 8: ("Documents", "payment-plan"),
             10: ("Images/MasterPlans", "site-plan"), 11: ("Images/MasterPlans", "layout-plan"),
             12: ("Images/UnitPlans", "unit-plan"), 80: ("Images/Photos", "amenity"), 759: ("Documents", "rera-qr")}

    def discover(self, client, city, locality=None):
        found = []
        for sitemap in sitemap_urls(client.page("https://www.proptiger.com/secure-sitemap-index.xml", self.hosts)):
            if not re.search(r"/secure-sitemap-project(-\w+)?\.xml", sitemap):
                continue
            for u in sitemap_urls(client.page(sitemap, self.hosts)):
                parts = urlsplit(u).path.strip("/").split("/")
                if len(parts) == 3 and city_key(parts[0]) == city_key(city) and re.search(r"-\d+$", parts[2]):
                    if not locality or slug(locality) in parts[1]:
                        found.append(u)
        return list(dict.fromkeys(found))

    def parse(self, url, html):
        try:
            stream, data = next_data(html, '"ok":true,"project":')
            place = data["locality"]
            name, locality, city = data["name"], place["label"], place["suburb"]["city"]["label"]
        except (ValueError, KeyError, TypeError) as exc:
            raise FetchError("page layout not recognised (%r): %s" % (exc, url))
        project = Project(self.name, url, name, state_of(city) or "UnknownState", city, locality or "UnknownLocality")

        def day(value):
            return time.strftime("%Y-%m-%d", time.gmtime(value / 1000)) if isinstance(value, (int, float)) and value > 0 else None

        units = data.get("properties") or []
        d = {
            "about": resolve(stream, data.get("description")),
            "builder_name": (data.get("builder") or {}).get("name"),
            "location": {k: v for k, v in (("street", data.get("address")), ("lat", data.get("latitude")),
                                           ("lng", data.get("longitude"))) if v},
            "status": data.get("projectStatus"), "config": data.get("unitTypeString"),
            "min_price_inr": data.get("minPrice"), "max_price_inr": data.get("maxPrice"),
            "area_range_min": data.get("minCarpetArea"), "area_range_max": data.get("maxCarpetArea"),
            "land_parcel": data.get("sizeInAcres"), "no_of_units": data.get("totalUnits"),
            "launch_date": day(data.get("launchDate")), "target_possession": day(data.get("possessionDate")),
            "rera": [{"number": data["reraRegistrationNumber"]}] if data.get("reraRegistrationNumber") else [],
            "amenities": [a.get("amenityDisplayName") for a in data.get("projectAmenities") or []],
            "specifications": data.get("specifications"),
            "units": [{"type": u.get("unitName"), "carpet_area_sqft": u.get("carpetArea"),
                       "price_inr": u.get("agreementPrice")} for u in units],
            "videos": ["https://youtu.be/%s" % v["videoUrl"] for v in data.get("videoUrls") or [] if v.get("videoUrl")],
        }
        project.details = {k: v for k, v in d.items() if v not in (None, "", 0, [], {})}
        for image in (data.get("images") or []) + [i for u in units for i in u.get("images") or []]:
            if image.get("absolutePath"):
                category, label = self.kinds.get(image.get("imageTypeId"), ("Images/Photos", "photo"))
                project.add(category, label, urljoin(self.media, image["absolutePath"]))
        if data.get("brochureUrl"):
            project.add("Documents", "brochure", urljoin(self.media, data["brochureUrl"]))
        return project


class NinetyNineAcres:
    name = "99acres"
    domain = "99acres.com"
    hosts = {"www.99acres.com"}

    def discover(self, client, city, locality=None):
        raise SiteBlocked("99acres.com refuses automated access. Save pages from your browser and use "
                          "the 'import' command instead (see README)")

    def parse(self, url, html):
        return self.discover(None, None)


SITES = {s.name: s for s in (Housiey(), MagicBricks(), PropTiger(), NinetyNineAcres())}


def site_for(url):
    host = urlsplit(url).netloc.lower()
    for site in SITES.values():
        if host == site.domain or host == "www." + site.domain:
            return site
    return None
