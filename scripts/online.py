"""Online log: who played today and the most players online at once today.

Checks https://api.xinabox.net/server every 30 seconds for about 5 h 45 min (one GitHub
Actions run), then the next run takes over (online.yml starts it). Days run 12am to 12am
US Eastern, like the weekly report. Results go to today.json on the `online-log` branch
(one commit, replaced each time, so the branch never grows), which the site reads from
raw.githubusercontent.com. Keeps the last 7 days.

Also writes dia.json there: everyone's diamond total (/dia) at 12am US Eastern each day, so the site
can show Daily / Weekly / Monthly Diamonds (Net) = live total minus the total at the start of the day,
week (Sunday) or month. Older days come from the weekly report's snapshots in data/ until there are
real midnight ones ("t" is null for those).

Also writes streaks.json there: daily login streaks (days in a row a player was seen online, 12am-12am
US Eastern). "cov" counts the successful checks each day; a missed day doesn't break anyone's streak
if the checker itself was down for much of that day (fewer than GOOD_DAY checks).
"""
import glob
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
DIA_FILE = "dia.json"
DIA = {}                         # "YYYY-MM-DD" -> {"t": ms or None, "full": bool, "v": {name: total}}
POLL = 30                        # seconds between checks
SAVE = 300                       # push at most every 5 minutes (sooner for a new max)
RUN_FOR = int(os.environ.get("RUN_FOR", 5 * 3600 + 45 * 60))
KEEP_DAYS = 7
STREAK_FILE = "streaks.json"
STREAKS = {}                     # {"since": date, "cov": {date: checks}, "players": {lower name: {...}}}
GOOD_DAY = int(0.6 * 86400 / POLL)   # a day with fewer checks than this counts as checker downtime
KEEP_COV = 90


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
        with open(os.path.join(DIR, DIA_FILE)) as f:
            DIA.update(json.load(f).get("days", {}))
    except Exception:
        pass
    try:
        with open(os.path.join(DIR, STREAK_FILE)) as f:
            STREAKS.update(json.load(f))
    except Exception:
        pass
    try:
        with open(os.path.join(DIR, FILE)) as f:
            return json.load(f)
    except Exception:
        return {}


def push(data):
    with open(os.path.join(DIR, FILE), "w") as f:
        json.dump(data, f, separators=(",", ":"))
    prune_dia()
    with open(os.path.join(DIR, DIA_FILE), "w") as f:
        json.dump({"updated": int(time.time() * 1000), "tz": "America/New_York", "days": DIA}, f, separators=(",", ":"))
    prune_streaks()
    with open(os.path.join(DIR, STREAK_FILE), "w") as f:
        json.dump(STREAKS, f, separators=(",", ":"))
    for name in os.listdir(DIR):
        if name not in (FILE, DIA_FILE, STREAK_FILE, ".git"):
            git("rm", "-rfq", name, check=False)
    git("add", FILE, DIA_FILE, STREAK_FILE)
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


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "xinaboxsmp-site"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def get_dia():
    """Everyone's diamond total right now (all pages of /dia)."""
    out, f = {}, 1
    while True:
        d = get_json("https://api.xinabox.net/dia?from=%d&to=%d" % (f, f + 499))
        rows = d.get("entries", []) if isinstance(d, dict) else d
        for r in rows:
            if r.get("name") and isinstance(r.get("total"), (int, float)):
                out[r["name"]] = r["total"]
        if len(rows) < 500:
            return out
        f += 500


def seed_dia(today):
    """Fill earlier days from the weekly report's snapshots (data/snap-*.json) when there's no midnight one."""
    for path in glob.glob(os.path.join("data", "snap-*.json")):
        day = os.path.basename(path)[5:15]
        if day >= today or day in DIA:
            continue
        try:
            with open(path) as f:
                pl = json.load(f)["players"]
            DIA[day] = {"t": None, "full": False, "v": {p["name"]: p["dia"] for p in pl.values() if p.get("dia") is not None}}
        except Exception as e:
            print("couldn't read", path, e)


def prune_dia():
    """Keep what this month and this week need (plus a few days for safety)."""
    t = dt.datetime.now(TZ).date()
    week = t - dt.timedelta(days=(t.weekday() + 1) % 7)
    keep = (min(week, t.replace(day=1)) - dt.timedelta(days=3)).isoformat()
    for k in [k for k in DIA if k < keep]:
        del DIA[k]


def day_add(d, n):
    return (dt.date.fromisoformat(d) + dt.timedelta(days=n)).isoformat()


def forgiven(day):
    """True if the checker was down for much of this day (so a missed day doesn't count)."""
    return day >= STREAKS.get("since", "9999") and STREAKS["cov"].get(day, 0) < GOOD_DAY


def seen(name, day):
    """A player was seen online on this day: extend or restart their streak."""
    pl = STREAKS.setdefault("players", {})
    k = name.lower()
    p = pl.get(k)
    if p is None:
        pl[k] = {"name": name, "cur": 1, "best": 1, "start": day, "last": day}
        return True
    p["name"] = name
    if p["last"] >= day:
        return False
    d, ok = day_add(p["last"], 1), True
    while d < day:
        if not forgiven(d):
            ok = False
            break
        d = day_add(d, 1)
    if ok:
        p["cur"] += 1
    else:
        p["cur"], p["start"] = 1, day
    p["best"] = max(p.get("best", 0), p["cur"])
    p["last"] = day
    return True


def seed_streaks(days, today):
    """First run: build streaks from the days already in today.json (those days count as fully checked)."""
    if STREAKS.get("players"):
        return
    STREAKS.clear()
    past = sorted(k for k in days if k < today)
    STREAKS["since"] = today
    STREAKS["cov"] = {k: GOOD_DAY for k in past}
    STREAKS["players"] = {}
    for k in past + ([today] if today in days else []):
        for n in days[k].get("players", {}):
            seen(n, k)
    print("seeded login streaks for", len(STREAKS["players"]), "players from", len(past), "earlier days")


def prune_streaks():
    cov = STREAKS.get("cov", {})
    for k in sorted(cov)[:-KEEP_COV]:
        del cov[k]
    t = dt.datetime.now(TZ).date().isoformat()
    STREAKS["today"] = t
    STREAKS["updated"] = int(time.time() * 1000)
    STREAKS["good_day"] = GOOD_DAY
    # completed days the checker was mostly down: the site doesn't end streaks over these
    STREAKS["forgive"] = sorted(k for k in cov if k < t and forgiven(k))


def get_server():
    req = urllib.request.Request(API, headers={"User-Agent": "xinaboxsmp-site"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def main():
    old = setup()
    days = old.get("days", {}) if isinstance(old, dict) else {}
    weekly_sent = old.get("weekly_sent") if isinstance(old, dict) else None
    seed_dia(dt.datetime.now(TZ).date().isoformat())
    seed_streaks(days, dt.datetime.now(TZ).date().isoformat())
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
        if today not in DIA:
            try:
                DIA[today] = {"t": int(time.time() * 1000), "full": True, "v": get_dia()}
                print("saved the diamond totals for", today, len(DIA[today]["v"]))
                save(days, weekly_sent)
            except Exception as e:
                print("diamond totals failed:", e)
        try:
            s = get_server()
            names = [str(n) for n in (s.get("players") or []) if n]
            count = int(s.get("online") or len(names))
        except Exception as e:
            print("check failed:", e)
            names, count = None, 0
        if names is not None:
            cov = STREAKS.setdefault("cov", {})
            cov[today] = cov.get(today, 0) + 1
            for n in names:
                if seen(n, today):
                    dirty = True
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
