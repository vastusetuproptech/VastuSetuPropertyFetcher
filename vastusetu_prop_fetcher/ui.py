"""Local control page. Listens on this computer only."""
import json
import os
import secrets
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .geo import STATES, cities_in
from .http import FetchError
from .jobs import all_jobs, load_settings, save_settings
from .other import OtherSite
from .storage import prepare_output

THEMES = ("auto", "light", "dark")
HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = """<!DOCTYPE html><html lang="en" data-theme="__THEME__"><meta charset="utf-8"><title>VastuSetuPropFetcher</title>
<meta name="viewport" content="width=device-width"><link rel="icon" href="/logo.png">
<style>
*{box-sizing:border-box}
:root{color-scheme:light;--page:#f1efec;--card:#fff;--field:#fff;--ink:#2b2b2b;--soft:#555;--line:#d8d4ce;--edge:#8a8a8a;--main:#b84300;--onmain:#fff;--bad:#a11}
:root[data-theme=dark]{color-scheme:dark;--page:#161514;--card:#211f1e;--field:#2c2a28;--ink:#f0ece7;--soft:#b9b2aa;--line:#3d3936;--edge:#857d75;--main:#ff8a3c;--onmain:#1d1208;--bad:#ff9a8f}
@media(prefers-color-scheme:dark){:root[data-theme=auto]{color-scheme:dark;--page:#161514;--card:#211f1e;--field:#2c2a28;--ink:#f0ece7;--soft:#b9b2aa;--line:#3d3936;--edge:#857d75;--main:#ff8a3c;--onmain:#1d1208;--bad:#ff9a8f}}
body{font:15px/1.4 system-ui,sans-serif;color:var(--ink);background:var(--page);margin:0;height:100vh;display:grid;place-items:center;padding:12px}
main{background:var(--card);border:1px solid var(--line);border-radius:10px;width:100%;max-width:940px;height:100%;max-height:660px;display:grid;grid-template-columns:320px 1fr;overflow:hidden}
aside{border-right:1px solid var(--line);padding:16px 20px;display:flex;flex-direction:column;min-height:0}
aside img{width:236px;display:block;margin:0 auto 8px;background:#fff;border-radius:8px;padding:6px}h1{font-size:18px;margin:0;text-align:center}h2{font-size:16px;margin:16px 0 6px}
#jobs{overflow-y:auto;flex:1;min-height:0}form{padding:20px 24px;display:flex;flex-direction:column;gap:14px;overflow-y:auto;min-height:0}
.pair{display:grid;gap:14px;grid-template-columns:1fr 1fr}label,legend{font-weight:600}label{display:block}
input[type=text],input[type=number],select{width:100%;font:inherit;padding:7px 8px;border:1px solid var(--edge);border-radius:6px;margin-top:3px;background:var(--field);color:inherit}
fieldset{border:0;padding:0;margin:0}.sites{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:4px}.sites label{font-weight:400}
input[type=checkbox]{width:17px;height:17px;vertical-align:-3px;margin:0 3px 0 0;accent-color:var(--main)}
button{font:inherit;font-weight:600;padding:8px 18px;border-radius:6px;border:1px solid var(--edge);background:var(--field);color:var(--ink);cursor:pointer}
button.main{background:var(--main);border-color:var(--main);color:var(--onmain)}.row{display:flex;gap:12px;flex-wrap:wrap}
.panel{border-left:3px solid #e86100;padding-left:12px;display:grid;gap:10px}[hidden]{display:none!important}
.job{border-top:1px solid var(--line);padding:8px 0;overflow-wrap:anywhere;font-size:14px}.job button{padding:2px 12px;margin-top:4px}
progress{width:100%;accent-color:var(--main)}.note{color:var(--soft);font-size:13px;font-weight:400}#msg:empty{display:none}#msg.bad{color:var(--bad)}
@media(max-width:760px){body{height:auto;display:block}main{height:auto;max-height:none;grid-template-columns:1fr}aside{border-right:0}form{border-top:1px solid var(--line)}#jobs{max-height:240px}}
.theme{display:flex;align-items:center;gap:8px;font-weight:400;font-size:13px;margin-top:10px}.theme select{width:auto;padding:3px 6px;margin:0}
</style>
<main><aside><img src="/logo.png" alt="VastuSetu, way to your home"><h1>Property Fetcher</h1><h2>Jobs</h2><div id="jobs"></div>
<label class="theme">Appearance<select id="theme"><option value="auto">Same as computer</option><option value="light">Light</option><option value="dark">Dark</option></select></label></aside>
<form id="f">
<div class="pair"><label>State<select name="state"></select></label><label>City<select name="city"></select></label></div>
<fieldset><legend>Get data from</legend><div class="sites">
<label><input type="checkbox" name="housiey" checked> Housiey</label>
<label><input type="checkbox" name="magicbricks" checked> MagicBricks</label>
<label><input type="checkbox" name="proptiger" checked> PropTiger</label>
<label><input type="checkbox" name="acres"> 99acres</label>
<label><input type="checkbox" name="builder" checked> Builder websites</label>
<label><input type="checkbox" name="useOther"> Other</label></div></fieldset>
<div class="panel" id="otherPanel" hidden><label>Website address<input type="text" name="other" placeholder="https://www.example.com">
<span class="note">Enter a home page, or a single project page for the best result.</span></label></div>
<div class="panel" id="acresPanel" hidden><div class="note">99acres blocks automated access. Open the project in your browser, save it as
\u201cWeb page, complete\u201d, then import it here.</div>
<label>Saved page (full path)<input type="text" name="page" placeholder="/Users/you/Downloads/project.html"></label>
<div class="pair"><label>Project name<input type="text" name="pname"></label><label>Locality<input type="text" name="plocality"></label></div>
<div><button type="button" id="import">Import page</button></div></div>
<label>Save to<input type="text" name="output" required><span class="note">A folder on this computer, an office shared drive, or a synced Google Drive, OneDrive or Dropbox folder.</span></label>
<div class="pair"><label>Only this locality<input type="text" name="locality"><span class="note">Leave empty for all.</span></label>
<label>Maximum projects per site<input type="number" name="limit" min="1"><span class="note">Leave empty for all.</span></label></div>
<div class="note">Large cities have thousands of projects and can take days. Use a maximum for a first try.</div>
<div class="row"><button class="main">Start collecting</button><button type="button" id="open">Open data folder</button></div>
<div id="msg" role="status"></div></form></main>
<script>
const PLACES=__PLACES__,OUTPUT=__OUTPUT__,TOKEN='__TOKEN__',ALL='All cities';
const $=s=>document.querySelector(s),f=$('#f').elements;let last='',lost=false;
function options(sel,names){sel.replaceChildren(...names.map(n=>new Option(n)))}
options(f.state,Object.keys(PLACES));f.state.value='Maharashtra';
function cities(){options(f.city,[...PLACES[f.state.value],ALL])}cities();
if(f.state.value==='Maharashtra')f.city.value='Pune';f.state.onchange=cities;f.output.value=OUTPUT;
function panels(){$('#otherPanel').hidden=!f.useOther.checked;f.other.required=f.useOther.checked;$('#acresPanel').hidden=!f.acres.checked}
f.useOther.onchange=f.acres.onchange=panels;panels();
function say(text,bad){const m=$('#msg');m.textContent=text;m.className=bad?'bad':'';if(text)m.scrollIntoView({block:'nearest'})}
async function post(path,body,ok){say(ok?'Working\u2026':'');try{const r=await fetch(path,{method:'POST',headers:{'X-Token':TOKEN},body:JSON.stringify(body||{})});
 const d=await r.json();say(d.error||d.message||ok||'',!!d.error)}catch(e){say('The program is not running. Start it again.',true)}refresh()}
function el(tag,text,parent){const e=document.createElement(tag);e.textContent=text;parent.append(e);return e}
async function refresh(){let text;try{text=await(await fetch('/jobs')).text();if(lost){lost=false;say('')}}catch(e){lost=true;say('The program window was closed. Running jobs continue; start the program again to see them.',true);return}
 if(text===last)return;last=text;const jobs=JSON.parse(text),box=$('#jobs');box.textContent=jobs.length?'':'No jobs yet.';
 for(const j of jobs){const d=el('div','',box);d.className='job';el('strong',j.cities.join(', ')+' \u2013 '+j.state,d);
  el('div',`${j.processed} of ${j.total} projects: ${j.saved} saved, ${j.already_done} already complete, ${j.failed} with errors`,d);
  const live=['starting','running'].includes(j.state);
  if(live){const p=el('progress','',d);p.setAttribute('aria-label','Progress');if(j.total){p.max=j.total;p.value=j.processed}}
  if(j.message)el('div',j.message,d).className='note';
  if(live)el('button','Stop',d).onclick=()=>post('/stop',{job:j.id});
  else if(j.state!=='finished')el('button','Resume',d).onclick=()=>post('/resume',{job:j.id})}}
const root=document.documentElement;$('#theme').value=root.dataset.theme;
$('#theme').onchange=e=>{root.dataset.theme=e.target.value;post('/theme',{theme:e.target.value})};
function place(){return{state:f.state.value,city:f.city.value===ALL?'':f.city.value,output:f.output.value}}
$('#f').onsubmit=e=>{e.preventDefault();post('/start',{...place(),locality:f.locality.value,limit:f.limit.value,
 sites:['housiey','magicbricks','proptiger'].filter(s=>f[s].checked),builder:f.builder.checked,other:f.useOther.checked?f.other.value:''},'Started.')};
$('#import').onclick=()=>post('/import',{...place(),page:f.page.value,name:f.pname.value,locality:f.plocality.value},'Imported.');
$('#open').onclick=()=>post('/open',{output:f.output.value});refresh();setInterval(refresh,2000);
</script></html>"""


def open_folder(path):
    if not os.path.isdir(path):
        raise FetchError("this folder does not exist yet; it is created when you start collecting")
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])


def text(data, key, needed=None):
    value = str(data.get(key) or "").strip()
    if needed and not value:
        raise FetchError("enter %s" % needed)
    return value


def options_from(data):
    state, city = text(data, "state"), text(data, "city")
    cities = [city] if city else cities_in(state)
    if not cities:
        raise FetchError("choose a state and a city")
    limit = text(data, "limit")
    if limit and (not limit.isdigit() or int(limit) < 1):
        raise FetchError("the maximum must be a whole number of 1 or more")
    sites = [s for s in ("housiey", "magicbricks", "proptiger") if s in data.get("sites", [])]
    other = text(data, "other") or None
    if other:
        OtherSite(other, state, cities[0])  # reports a bad address straight away
    if not sites and not other:
        raise FetchError("tick Housiey, MagicBricks, PropTiger or Other. Builder websites are looked up from the "
                         "projects found there, and 99acres pages are added with Import")
    return {"cities": cities, "state": state, "sites": sites, "other": other, "locality": text(data, "locality") or None,
            "limit": int(limit) if limit else None, "delay": 2.0, "builder": bool(data.get("builder")), "refresh": False,
            "output": text(data, "output", "a folder to save to")}


def make_server(root, output, port=0):
    """root is the local state folder, output the data folder offered first."""
    from .cli import ensure_idle, resume_job, start_job, stop_job
    token = secrets.token_urlsafe(24)

    def start(data):
        options = options_from(data)
        options["output"] = prepare_output(options["output"])
        start_job(root, options)
        save_settings(root, output=options["output"])

    def set_theme(data):
        if data.get("theme") not in THEMES:
            raise FetchError("unknown appearance")
        save_settings(root, theme=data["theme"])

    def import_page(data):
        from .collector import Collector
        page = os.path.expanduser(text(data, "page", "the path of the saved page").strip('"'))
        name, locality = text(data, "name", "the project name"), text(data, "locality", "the locality")
        city = text(data, "city", "a city: choose one instead of 'All cities'")
        ensure_idle(root)
        folder = prepare_output(text(data, "output", "a folder to save to"))
        collector = Collector(folder, root, builder=False)
        try:
            saved = collector.import_page(page, "99acres", text(data, "state"), city, locality, name)
        finally:
            collector.store.db.close()
        return "Imported %d files." % saved

    actions = {"/start": start, "/theme": set_theme, "/import": import_page, "/stop": lambda d: stop_job(root, d.get("job")) and None,
               "/resume": lambda d: resume_job(root, d.get("job")) and None,
               "/open": lambda d: open_folder(text(d, "output", "a folder"))}

    def script_json(value):
        return json.dumps(value).replace("<", "\\u003c")

    page = (PAGE.replace("__PLACES__", script_json(STATES)).replace("__TOKEN__", token)
            .replace("__OUTPUT__", script_json(output)))
    with open(os.path.join(HERE, "logo.png"), "rb") as fh:
        logo = fh.read()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body, kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            """Reject other websites that point a host name at this computer."""
            if self.headers.get("Host") == "127.0.0.1:%d" % self.server.server_port:
                return True
            self.send(403, b"{}")
            return False

        def do_GET(self):
            if not self.local():
                return
            if self.path == "/":
                saved = load_settings(root).get("theme")
                body = page.replace("__THEME__", saved if saved in THEMES else "auto")
                self.send(200, body.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/logo.png":
                self.send(200, logo, "image/png")
            elif self.path == "/jobs":
                keys = ("processed", "total", "saved", "already_done", "failed", "message")
                jobs = [dict({k: j.data.get(k) for k in keys}, id=j.id, state=j.state,
                             cities=j.data.get("options", {}).get("cities", [])) for j in all_jobs(root)[-10:][::-1]]
                self.send(200, json.dumps(jobs).encode())
            else:
                self.send(404, b"{}")

        def do_POST(self):
            if not self.local():
                return
            if not secrets.compare_digest(self.headers.get("X-Token", ""), token):
                return self.send(403, b"{}")
            try:
                size = min(int(self.headers.get("Content-Length", 0)), 100000)
                data = json.loads(self.rfile.read(size) or b"{}")
                message = actions[self.path](data)
                self.send(200, json.dumps({"message": message}).encode())
            except (FetchError, OSError, ValueError, KeyError) as exc:
                self.send(400, json.dumps({"error": str(exc)}).encode())

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(root, output, port=0, browser=True):
    server = make_server(root, output, port)
    url = "http://127.0.0.1:%d/" % server.server_port
    print("VastuSetuPropFetcher is open at %s\nClose this window to quit; background jobs keep running." % url, flush=True)
    if browser:
        webbrowser.open(url)
    server.serve_forever()
