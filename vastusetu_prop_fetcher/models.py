"""3D floor plans: downloadable model files, and links to online 3D viewers."""
import html as htmllib
import re
from urllib.parse import urljoin, urlsplit

EXTENSIONS = "glb|gltf|obj|fbx|dae|stl|3ds|3dm|3mf|skp|usdz|ifc|rvt|ply|blend|dwg|dxf"
MODEL = re.compile(r"\.(%s)$" % EXTENSIONS, re.I)
LINK = re.compile(r"""(?:https?://|/)[^\s"'<>\\()]+?\.(?:%s)(?=["'\\?\s<)])""" % EXTENSIONS, re.I)
VIEWER = re.compile(r"""https://(?:my\.matterport\.com|sketchfab\.com|(?:[\w-]+\.)?kuula\.co|tours\.[\w.-]+|"""
                    r"""(?:[\w-]+\.)?3dvista\.com|(?:[\w-]+\.)?coohom\.com|(?:[\w-]+\.)?floorplanner\.com)/[^\s"'<>\\]+""", re.I)


def add_models(project, page_url, page, hosts=None):
    """Add the page's 3D files to the project and note its viewers. hosts limits where files may come from."""
    text = htmllib.unescape(page.replace("\\u002F", "/").replace("\\/", "/"))
    for link in dict.fromkeys(LINK.findall(text)):
        url = re.sub(r"^http:", "https:", urljoin(page_url, link))
        if hosts is None or urlsplit(url).netloc in hosts:
            kind = MODEL.search(urlsplit(url).path).group(1).upper()
            project.add("FloorPlan/" + kind, "%s-3d-floor-plan" % project.site, url)
    viewers = list(dict.fromkeys(VIEWER.findall(text)))
    if viewers:
        project.details["online_3d_views"] = viewers[:20]
