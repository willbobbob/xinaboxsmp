"""Online log: who played today and the most players online at once today.

Checks https://api.xinabox.net/server every 30 seconds for about 5 h 45 min (one GitHub
Actions run), then the next run takes over (online.yml starts it). Days run 12am to 12am
US Eastern, like the weekly report. Results go to today.json on the `online-log` branch
(one commit, replaced each time, so the branch never grows), which the site reads from
raw.githubusercontent.com. Keeps the last 7 days.
"""
import datetime as dt
import json
import os
import subprocess
import time
import urllib.request
from zoneinfo import ZoneInfo

API = "https://api.xinabox.net/server"
TZ = ZoneInfo("America/New_York")
BRANCH = "online-log"
DIR = "log"                      # worktree for the online-log branch
FILE = "today.json"
POLL = 30                        # seconds between checks
SAVE = 300                       # push at most every 5 minutes (sooner for a new max)
RUN_FOR = int(os.environ.get("RUN_FOR", 5 * 3600 + 45 * 60))
KEEP_DAYS = 7


def git(*a, cwd=DIR, check=True):
    return subprocess.run(["git", *a], cwd=cwd, check=check, capture_output=True, text=True)


def setup():
    """Check out the online-log branch into DIR (create it if it doesn't exist yet)."""
    git("worktree", "remove", "--force", DIR, cwd=".", check=False)
    git("worktree", "prune", cwd=".", check=False)
    if git("fetch", "-q", "origin", BRANCH, cwd=".", check=False).returncode == 0:
        git("worktree", "add", "-q", "-B", BRANCH, DIR, "FETCH_HEAD", cwd=".")
    else:
        git("worktree", "add", "-q", "--detach", DIR, cwd=".")
        git("checkout", "-q", "--orphan", BRANCH)
        git("rm", "-rfq", ".", check=False)
    try:
        with open(os.path.join(DIR, FILE)) as f:
            return json.load(f)
    except Exception:
        return {}


def push(data):
    with open(os.path.join(DIR, FILE), "w") as f:
        json.dump(data, f, separators=(",", ":"))
    for name in os.listdir(DIR):
        if name not in (FILE, ".git"):
            git("rm", "-rfq", name, check=False)
    git("add", FILE)
    # one commit only, made fresh each time, so the branch never grows
    tree = git("write-tree").stdout.strip()
    commit = git("commit-tree", tree, "-m", "Online log").stdout.strip()
    git("update-ref", "refs/heads/" + BRANCH, commit)
    for i in range(4):
        if git("push", "-q", "-f", "origin", BRANCH, check=False).returncode == 0:
            return True
        time.sleep(5 * (i + 1))
    print("push failed")
    return False


def save(days, weekly_sent=None):
    for k in sorted(days)[:-KEEP_DAYS]:
        del days[k]
    return push({"updated": int(time.time() * 1000), "today": dt.datetime.now(TZ).date().isoformat(),
                 "tz": "America/New_York", "weekly_sent": weekly_sent, "days": days})


def start_weekly():
    """Start the weekly report right after 12am US Eastern on Sunday (GitHub's own schedule can be hours late)."""
    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not tok or not repo:
        return False
    req = urllib.request.Request("https://api.github.com/repos/%s/actions/workflows/weekly.yml/dispatches" % repo,
                                 data=json.dumps({"ref": "main"}).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json",
                                          "User-Agent": "xinaboxsmp-site"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 204
    except Exception as e:
        print("couldn't start the weekly report:", e)
        return False


def get_server():
    req = urllib.request.Request(API, headers={"User-Agent": "xinaboxsmp-site"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def main():
    old = setup()
    days = old.get("days", {}) if isinstance(old, dict) else {}
    weekly_sent = old.get("weekly_sent") if isinstance(old, dict) else None
    start = time.time()
    last_push = 0
    dirty = False
    while True:
        now = time.time()
        if now - start > RUN_FOR:
            break
        et = dt.datetime.now(TZ)
        today = et.date().isoformat()
        if et.weekday() == 6 and (et.hour, et.minute) >= (0, 5) and weekly_sent != today:
            if start_weekly():
                weekly_sent = today
                print("started the weekly report for", today)
                save(days, weekly_sent)
        try:
            s = get_server()
            names = [str(n) for n in (s.get("players") or []) if n]
            count = int(s.get("online") or len(names))
        except Exception as e:
            print("check failed:", e)
            names, count = None, 0
        if names is not None:
            d = days.setdefault(today, {"max": 0, "max_at": None, "players": {}})
            ms = int(now * 1000)
            new_max = max(count, len(names)) > d["max"]
            if new_max:
                d["max"] = max(count, len(names))
                d["max_at"] = ms
                dirty = True
            pl = d["players"]
            for n in names:
                if n not in pl:
                    pl[n] = [ms, ms]          # first seen, last seen
                    dirty = True
                else:
                    pl[n][1] = ms
            if names:
                dirty = True               # last-seen times moved
            if dirty and (now - last_push >= SAVE or new_max or last_push == 0):
                if save(days, weekly_sent):
                    last_push, dirty = now, False
        time.sleep(max(1, POLL - (time.time() - now)))
    if dirty:
        save(days, weekly_sent)

if __name__ == "__main__":
    main()
