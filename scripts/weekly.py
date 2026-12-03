#!/usr/bin/env python3
"""
Builds weekly.json for the xinabox SMP website.

Every day it:
  1. asks the server's web API for every player's profile,
  2. saves today's totals in data/snap-YYYY-MM-DD.json,
  3. compares them with the snapshot from 7 days ago,
  4. writes the top 5 per category to weekly.json.

Only uses Python's standard library.
"""
import datetime as dt
import glob
import json
import os
import sys
import time
from zoneinfo import ZoneInfo
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("API_BASE", "https://api.xinabox.net").rstrip("/")
THROTTLE = float(os.environ.get("THROTTLE", "0.7"))  # seconds between requests (API limit is 120 a minute)
WINDOW_DAYS = 7
KEEP_DAYS = 35
TOP = 5
BLOCK = {"enferie"}  # players left out of the report (lowercase)
DATA_DIR = "data"
OUT = "weekly.json"

# report category -> field name in the saved snapshot
CATS = [("playtime", "play"), ("diamonds", "dia"), ("fishing", "fish"), ("mining", "mined"), ("deaths", "deaths")]


def today():
    """Today's date in US Eastern time, because the week runs Sunday 12am to Sunday 12am there."""
    t = os.environ.get("TODAY")
    return dt.date.fromisoformat(t) if t else dt.datetime.now(ZoneInfo("America/New_York")).date()


def get(path, tries=4):
    """GET a JSON answer from the API. Returns None if it fails or the player doesn't exist."""
    for _ in range(tries):
        try:
            req = urllib.request.Request(
                API + path,
                headers={"User-Agent": "xinabox-weekly-report/1.0", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            time.sleep(THROTTLE)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(20 if e.code == 429 else 3)
        except Exception:
            time.sleep(3)
    return None


def entries(obj):
    """Finds the list of players in an API answer, whatever it is wrapped in."""
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj) and any("name" in x for x in obj):
            return obj
        return []
    if isinstance(obj, dict):
        for k in ("entries", "players", "leaderboard", "results", "items", "data"):
            if k in obj:
                r = entries(obj[k])
                if r:
                    return r
        for v in obj.values():
            if isinstance(v, (list, dict)):
                r = entries(v)
                if r:
                    return r
    return []


def player_names():
    """Every player we can find from the cosmetics owners list and the playtime and diamond leaderboards."""
    names = {}
    for path in ("/cosmetics/owners", "/playtime", "/dia"):
        for e in entries(get(path + "?from=1&to=500")):
            n = e.get("name")
            if isinstance(n, str) and n:
                names[n.lower()] = n
    return names


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def profile(name):
    d = get("/players/" + urllib.parse.quote(name))
    if not isinstance(d, dict):
        return None
    st = d.get("stats") or {}
    pt = d.get("playtime") or {}
    dia = d.get("diamonds") or {}
    return {
        "name": d.get("name") or name,
        "first_joined": num(d.get("first_joined")),
        "play": num(pt.get("active_minutes")),
        "dia": num(dia.get("total")),
        "fish": num(st.get("fish_caught")),
        "mined": num(st.get("blocks_mined")),
        "deaths": num(st.get("deaths")),
    }


def load_snaps():
    out = {}
    for f in glob.glob(os.path.join(DATA_DIR, "snap-*.json")):
        try:
            with open(f) as fh:
                d = json.load(fh)
            out[dt.date.fromisoformat(d["date"])] = d
        except Exception:
            pass
    return out


def pick_base(snaps, t):
    """The report is published on Sunday (US Eastern) and covers the week that just ended.
    Its start is the snapshot from the Sunday before. Returns None if there isn't one yet."""
    if t.weekday() != 6:
        return None
    lo, hi = t - dt.timedelta(days=9), t - dt.timedelta(days=7)
    ok = [d for d in snaps if lo <= d <= hi]
    return max(ok) if ok else None


def compute(cur, base_snap, base_date):
    base = base_snap["players"]
    base_ms = int(dt.datetime(base_date.year, base_date.month, base_date.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
    res = {cat: [] for cat, _ in CATS}
    for key, c in cur.items():
        if key in BLOCK:
            continue
        b = base.get(key)
        for cat, field in CATS:
            cv = c.get(field)
            if cv is None:
                continue
            if b is None:
                # Not in the old snapshot. Only count them if they truly joined since then,
                # otherwise their whole history would look like one week.
                fj = c.get("first_joined")
                if fj is None or fj < base_ms:
                    continue
                bv = 0
            else:
                bv = b.get(field)
                if bv is None:
                    continue
            delta = cv - bv
            if delta > 0:
                res[cat].append((delta, c["name"]))
    out = {}
    for cat, rows in res.items():
        rows.sort(key=lambda r: (-r[0], r[1].lower()))
        out[cat] = [{"name": n, "value": v} for v, n in rows[:TOP]]
    return out


def write_json(path, obj):
    with open(path, "w") as fh:
        json.dump(obj, fh, separators=(",", ":"))


def main():
    t = today()
    sun_file = os.path.join(DATA_DIR, "snap-%s.json" % t.isoformat())
    if t.weekday() == 6 and os.path.exists(sun_file):
        # Sunday snapshot already taken near midnight: keep it, just rebuild the report from it.
        with open(sun_file) as fh:
            cur = json.load(fh)["players"]
        names = {k: v["name"] for k, v in cur.items()}
        reuse = True
    else:
        reuse = False
        names = player_names()
    if len(names) < 5:
        print("Found too few players (%d). Stopping so nothing wrong gets saved." % len(names))
        sys.exit(1)
    print("Found %d players" % len(names))

    if not reuse:
        cur = {}
        for key, nm in sorted(names.items()):
            p = profile(nm)
            if p:
                cur[key] = p
    if len(cur) < 0.8 * len(names):
        print("Only got %d of %d profiles. Stopping so nothing wrong gets saved." % (len(cur), len(names)))
        sys.exit(1)

    snaps = load_snaps()
    base_date = pick_base(snaps, t)

    os.makedirs(DATA_DIR, exist_ok=True)
    if not reuse:
        write_json(sun_file, {"date": t.isoformat(), "players": cur})

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if base_date is not None:
        days = (t - base_date).days
        report = {
            "status": "ok",
            "generated": now,
            "from": base_date.isoformat(),
            "to": t.isoformat(),
            "days": days,
            "partial": False,
            "categories": compute(cur, snaps[base_date], base_date),
        }
        write_json(OUT, report)
        print("Published the report for %s to %s." % (report["from"], report["to"]))
    else:
        # Not a publishing day (or no starting snapshot yet): keep the last report as it is.
        keep = False
        try:
            with open(OUT) as fh:
                keep = json.load(fh).get("status") == "ok"
        except Exception:
            pass
        if keep:
            print("Saved a snapshot. The report is only updated on Sundays.")
        else:
            sundays = [d for d in snaps if d.weekday() == 6 and d <= t]
            first_sun = min(sundays) if sundays else t + dt.timedelta(days=(6 - t.weekday()) % 7)  # the Sunday the first week starts
            first = first_sun + dt.timedelta(days=7)
            write_json(OUT, {
                "status": "collecting",
                "generated": now,
                "started": t.isoformat(),
                "message": "The first weekly report comes out Sunday %s. Reports are published every Sunday at 12am US Eastern." % first.strftime("%b %-d"),
            })
            print("Saved a snapshot. First report on %s." % first.isoformat())

    # tidy: remove snapshots older than KEEP_DAYS
    cutoff = t - dt.timedelta(days=KEEP_DAYS)
    for d in list(snaps):
        if d < cutoff:
            try:
                os.remove(os.path.join(DATA_DIR, "snap-%s.json" % d.isoformat()))
            except OSError:
                pass


if __name__ == "__main__":
    main()
