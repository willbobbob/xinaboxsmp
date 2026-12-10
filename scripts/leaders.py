#!/usr/bin/env python3
"""
Builds leaders.json for the xinabox SMP website: how many vanilla stat
leaderboards each player is #1 on (blocks mined, items used, mobs killed...).

Once a day it reads every player's full vanilla stats (/stats/<name>), finds the
top value of every stat, and counts how many each player leads. Players tied for
the top all count it. Stats where the best value is 0 don't count.

Only uses Python's standard library.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("API_BASE", "https://api.xinabox.net").rstrip("/")
THROTTLE = float(os.environ.get("THROTTLE", "0.6"))  # seconds between requests (API limit is 120 a minute)
OUT = "leaders.json"


def get(path, tries=4):
    """GET a JSON answer from the API. Returns None if it fails or doesn't exist."""
    for _ in range(tries):
        try:
            req = urllib.request.Request(API + path, headers={"User-Agent": "xinabox-leaders/1.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            time.sleep(THROTTLE)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                time.sleep(THROTTLE)
                return None
            time.sleep(20 if e.code == 429 else 3)
        except Exception:
            time.sleep(3)
    return None


def players():
    """Every player name, from the player ID list."""
    names, start = [], 1
    while True:
        d = get("/ids?from=%d&to=%d" % (start, start + 499))
        rows = (d or {}).get("entries") or [] if isinstance(d, dict) else (d or [])
        names += [r["name"] for r in rows if isinstance(r, dict) and r.get("name")]
        if len(rows) < 500:
            return names
        start += 500


def short(k):
    return str(k).split(":", 1)[-1]


def main():
    names = players()
    print("Players:", len(names))
    best = {}  # (category, stat) -> [value, [names]]
    read = 0
    for i, n in enumerate(names):
        d = get("/stats/" + urllib.parse.quote(n))
        st = (d or {}).get("stats") if isinstance(d, dict) else None
        if not isinstance(st, dict):
            continue
        read += 1
        name = d.get("name") or n
        for cat, vals in st.items():
            if not isinstance(vals, dict):
                continue
            for stat, v in vals.items():
                if not isinstance(v, (int, float)) or v <= 0:
                    continue
                key = (short(cat), short(stat))
                b = best.get(key)
                if b is None or v > b[0]:
                    best[key] = [v, [name]]
                elif v == b[0]:
                    b[1].append(name)
        if (i + 1) % 50 == 0:
            print("  read", i + 1)
    if read < len(names) * 0.5:
        raise SystemExit("Only read %d of %d players; not saving." % (read, len(names)))

    lead = {}
    for (cat, stat), (v, who) in best.items():
        for n in who:
            lead.setdefault(n, []).append([cat, stat, v, len(who) > 1])
    rows = [{"name": n, "count": len(s), "stats": sorted(s, key=lambda x: (x[0], x[1]))} for n, s in lead.items()]
    rows.sort(key=lambda r: (-r["count"], r["name"].lower()))
    out = {"updated": int(time.time() * 1000), "players_read": read, "stats": len(best), "leaders": rows}
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print("Stats:", len(best), "Leaders:", len(rows), "Top:", [(r["name"], r["count"]) for r in rows[:5]])


if __name__ == "__main__":
    main()
