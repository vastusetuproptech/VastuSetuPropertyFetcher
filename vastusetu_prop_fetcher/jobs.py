"""Background jobs, tracked through files so it works alike on Windows and macOS."""
import os
import subprocess
import sys
import threading
import time

from .storage import read_json, write_json

LIVE = ("starting", "running")
STALE_SECONDS = 60


def jobs_dir(root):
    return os.path.join(root, "jobs")


def state_dir():
    """Local folder for settings, jobs and resume databases."""
    return os.path.abspath(os.environ.get("VASTUSETU_STATE") or os.path.join(os.path.expanduser("~"), ".vastusetu-prop-fetcher"))


def load_settings(state):
    return read_json(os.path.join(state, "settings.json")) or {}


def save_settings(state, **values):
    os.makedirs(state, exist_ok=True)
    write_json(os.path.join(state, "settings.json"), dict(load_settings(state), **values))


class Job:
    def __init__(self, root, job_id):
        self.root, self.id = root, job_id
        self.dir = os.path.join(jobs_dir(root), job_id)
        self.status_path = os.path.join(self.dir, "status.json")
        self.log_path = os.path.join(self.dir, "log.txt")
        self.stop_path = os.path.join(self.dir, "stop")
        self.data = read_json(self.status_path) or {}
        self._lock = threading.Lock()

    @classmethod
    def create(cls, root, options):
        base = time.strftime("%Y%m%d-%H%M%S")
        job_id, n = base, 2
        while os.path.exists(os.path.join(jobs_dir(root), job_id)):
            job_id, n = "%s-%d" % (base, n), n + 1
        os.makedirs(os.path.join(jobs_dir(root), job_id))
        job = cls(root, job_id)
        job.update(state="starting", options=options, started=time.strftime("%Y-%m-%d %H:%M:%S"),
                   total=0, processed=0, saved=0, already_done=0, failed=0, current="")
        return job

    @property
    def state(self):
        state = self.data.get("state", "unknown")
        if state in LIVE and time.time() - self.data.get("heartbeat", 0) > STALE_SECONDS:
            return "interrupted"
        return state

    def update(self, **values):
        with self._lock:
            self.data.update(values, heartbeat=time.time())
            write_json(self.status_path, self.data)

    def should_stop(self):
        return os.path.exists(self.stop_path)

    def request_stop(self):
        open(self.stop_path, "w").close()

    def prepare_restart(self):
        if os.path.exists(self.stop_path):
            os.remove(self.stop_path)
        self.update(state="starting", total=0, processed=0, saved=0, already_done=0, failed=0, current="", message="")

    def heartbeat(self):
        """Keep the heartbeat fresh; returns a function that ends it."""
        done = threading.Event()

        def beat():
            while not done.wait(5):
                try:
                    self.update()
                except OSError:
                    pass
        threading.Thread(target=beat, daemon=True).start()
        return done.set

    def spawn(self):
        package_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        with open(self.log_path, "a", encoding="utf-8") as log:
            subprocess.Popen([sys.executable, "-m", "vastusetu_prop_fetcher", "_run", self.id],
                             cwd=package_parent, env=dict(os.environ, VASTUSETU_STATE=self.root),
                              stdin=subprocess.DEVNULL, stdout=log, stderr=log, **kwargs)


def all_jobs(root):
    try:
        return [Job(root, d) for d in sorted(os.listdir(jobs_dir(root)))
                if os.path.exists(os.path.join(jobs_dir(root), d, "status.json"))]
    except FileNotFoundError:
        return []


def active_job(root):
    return next((j for j in all_jobs(root) if j.state in LIVE), None)
