"""Command line interface."""
import argparse
import os
import sys
import traceback

from . import __version__
from .geo import STATES, cities_in, state_of
from .http import FetchError, SiteBlocked, Stopped
from .jobs import LIVE, Job, active_job, all_jobs, load_settings, save_settings, state_dir
from .other import OtherSite
from .sites import SITES
from .storage import prepare_output

DEFAULT_OUTPUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "PropertyData")


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def delay(value):
    number = float(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1 second")
    return number


def site_list(value):
    names = [v.strip().lower() for v in value.split(",") if v.strip()]
    unknown = [n for n in names if n not in SITES]
    if unknown or not names:
        raise argparse.ArgumentTypeError("choose from %s" % ", ".join(SITES))
    return list(dict.fromkeys(names))


def build_parser():
    p = argparse.ArgumentParser(prog="VastuSetuPropFetcher", description="Collect property project data into local folders.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--output", help="data folder for this run (default: the saved one, see set-folder)")
    sub = p.add_subparsers(dest="command")

    c = sub.add_parser("ui", help="open the control page (default)")
    c.add_argument("--port", type=int, default=0)
    c.add_argument("--no-browser", action="store_true")

    c = sub.add_parser("collect", help="collect a city or a state in the background")
    where = c.add_mutually_exclusive_group(required=True)
    where.add_argument("--city", action="append", help="city name; repeat for several")
    where.add_argument("--state", help="every known city of a state")
    c.add_argument("--sites", type=site_list, default=["housiey", "magicbricks", "proptiger"], help="comma separated: %s" % ",".join(SITES))
    c.add_argument("--other", metavar="URL", help="another website: its home page or one project page")
    c.add_argument("--locality", help="only this locality, e.g. Kharadi")
    c.add_argument("--limit", type=positive, help="at most this many projects per site and city")
    c.add_argument("--delay", type=delay, default=2.0, help="seconds between pages (default 2, minimum 1)")
    c.add_argument("--no-builder", action="store_true", help="do not look at builders' own websites")
    c.add_argument("--refresh", action="store_true", help="re-read projects that are already complete")
    c.add_argument("--foreground", action="store_true", help="run in this window")

    c = sub.add_parser("project", help="collect one project page")
    c.add_argument("url")
    for name in ("state", "city", "locality"):
        c.add_argument("--" + name, help="needed for websites without built-in support" if name != "locality" else None)
    c.add_argument("--builder-url", help="the project's page on the builder's own website")
    c.add_argument("--no-builder", action="store_true")
    c.add_argument("--refresh", action="store_true")

    c = sub.add_parser("import", help="file a page saved from your browser (99acres, builder sites)")
    c.add_argument("page", help="the saved .html file")
    c.add_argument("--site", choices=list(SITES) + ["builder"], default="99acres")
    for name in ("state", "city", "locality", "name"):
        c.add_argument("--" + name, required=True)

    for name, text in (("status", "show jobs"), ("stop", "stop a job after its current step"),
                       ("resume", "continue a stopped or interrupted job"), ("logs", "show the end of a job's log")):
        c = sub.add_parser(name, help=text)
        c.add_argument("job", nargs="?", help="job id (default: latest)")
    sub.add_parser("set-folder", help="save the default data folder").add_argument("folder")
    sub.add_parser("cities", help="list known states and cities")
    sub.add_parser("_run").add_argument("job")
    return p


def run_job(job):
    from .collector import Collector, log
    o = job.data["options"]
    end_heartbeat = job.heartbeat()
    state, message = "failed", ""
    try:
        job.update(state="running")
        collector = Collector(o["output"], job.root, o["delay"], builder=o["builder"], refresh=o["refresh"], should_stop=job.should_stop)
        warnings = []
        sites = [SITES[s] for s in o["sites"]]
        if sites:
            warnings += collector.run(o["cities"], sites, o["locality"], o["limit"], job.update)
        if o.get("other"):
            for city in o["cities"]:
                site = OtherSite(o["other"], o.get("state") or state_of(city) or "UnknownState", city, o["locality"])
                warnings += collector.run([city], [site], None, o["limit"], job.update)
        state, message = "finished", "; ".join(warnings)
    except (Stopped, KeyboardInterrupt):
        state = "stopped"
    except Exception as exc:
        traceback.print_exc()
        message = str(exc)
    finally:
        end_heartbeat()
        job.update(state=state, message=message, current="")
        log("Job %s %s. %s" % (job.id, state, message))
    return 0 if state != "failed" else 1


def pick_job(root, job_id):
    jobs = all_jobs(root)
    found = [j for j in jobs if job_id in (None, j.id)]
    if not found:
        raise FetchError("no such job" if job_id else "no jobs yet")
    return found[-1]


def ensure_idle(root):
    job = active_job(root)
    if job:
        raise FetchError("job %s is already running; stop it or wait for it to finish" % job.id)


def show(job):
    d = job.data
    o = d.get("options", {})
    print("%s  %-11s %s  [%s]" % (job.id, job.state, ", ".join(o.get("cities", [])), ", ".join(o.get("sites", []) + ([o["other"]] if o.get("other") else []))))
    print("    %s of %s projects: %s saved, %s already complete, %s with errors" % (
        d.get("processed"), d.get("total"), d.get("saved"), d.get("already_done"), d.get("failed")))
    for key in ("current", "message"):
        if d.get(key):
            print("    %s: %s" % (key, d[key]))


def start_job(root, options, spawn=True):
    ensure_idle(root)
    job = Job.create(root, options)
    if spawn:
        job.spawn()
    return job


def stop_job(root, job_id=None):
    job = pick_job(root, job_id) if job_id else active_job(root)
    if not job or job.state not in LIVE:
        raise FetchError("no running job")
    job.request_stop()
    return job


def resume_job(root, job_id=None):
    job = pick_job(root, job_id)
    ensure_idle(root)
    job.prepare_restart()
    job.spawn()
    return job


def data_folder(state):
    return load_settings(state).get("output") or DEFAULT_OUTPUT


def dispatch(args):
    root = state_dir()
    output = args.output or data_folder(root)
    if args.command in (None, "ui"):
        from .ui import serve
        serve(root, output, getattr(args, "port", 0), not getattr(args, "no_browser", False))
    elif args.command == "cities":
        for state, cities in STATES.items():
            print("%s: %s" % (state, ", ".join(cities)))
    elif args.command == "set-folder":
        save_settings(root, output=prepare_output(args.folder))
        print("Data folder: %s" % data_folder(root))
    elif args.command == "collect":
        cities = args.city or cities_in(args.state)
        if not cities:
            raise FetchError("unknown state '%s'; run the 'cities' command" % args.state)
        job = start_job(root, {"output": prepare_output(output), "cities": cities, "state": args.state,
                               "sites": args.sites, "other": args.other, "locality": args.locality, "limit": args.limit,
                               "delay": args.delay, "builder": not args.no_builder, "refresh": args.refresh},
                        spawn=not args.foreground)
        if args.foreground:
            return run_job(job)
        print("Started background job %s.\nFiles go to %s\nUse 'status', 'logs' or 'stop' to follow or end it." % (job.id, job.data["options"]["output"]))
    elif args.command == "_run":
        return run_job(pick_job(root, args.job))
    elif args.command == "status":
        jobs = all_jobs(root) if not args.job else [pick_job(root, args.job)]
        for job in jobs[-10:]:
            show(job)
        if not jobs:
            print("No jobs yet.")
    elif args.command == "stop":
        print("Stopping job %s." % stop_job(root, args.job).id)
    elif args.command == "resume":
        print("Resumed job %s; completed projects are skipped." % resume_job(root, args.job).id)
    elif args.command == "logs":
        job = pick_job(root, args.job)
        if not os.path.exists(job.log_path):
            raise FetchError("this job ran in the foreground and has no log")
        with open(job.log_path, encoding="utf-8", errors="replace") as fh:
            print("".join(fh.readlines()[-40:]), end="")
    else:
        from .collector import Collector
        ensure_idle(root)
        output = prepare_output(output)
        if args.command == "import":
            Collector(output, root, builder=False).import_page(args.page, args.site, args.state, args.city, args.locality, args.name)
        else:
            result = Collector(output, root, builder=not args.no_builder, refresh=args.refresh).collect_url(
                args.url, args.builder_url, args.state, args.city, args.locality)
            print("Result: %s" % result.replace("_", " "))
            return 1 if result == "failed" else 0
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        return dispatch(build_parser().parse_args(argv))
    except (FetchError, SiteBlocked, OSError) as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("Cancelled.")
        return 130
