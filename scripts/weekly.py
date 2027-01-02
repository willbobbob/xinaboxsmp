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

# report category -> field name in the saved snapshot.
# Every category is worked out each week; the website decides which ones to show.
CATS = [
    ("playtime", "play"),          # active playtime (minutes, AFK not counted)
    ("total_playtime", "tplay"),   # playtime including AFK (minutes)
    ("afk", "afk"),                # AFK time (minutes)
    ("diamonds", "dia"),           # diamonds held (net)
    ("fishing", "fish"),           # fish caught
    ("fish_loot", "floot"),        # fishing loot rolls (all rarities)
    ("best_catches", "frare"),     # rare + epic fishing loot
    ("epic_catches", "fepic"),     # epic fishing loot
    ("mining", "mined"),           # blocks mined
    ("placed", "placed"),          # blocks placed (minecraft:used of block items, see blocks.txt)
    ("mine_loot", "mloot"),        # mining loot rolls (all rarities)
    ("lucky_miner", "mrare"),      # rare + epic mining loot
    ("epic_finds", "mepic"),       # epic mining loot
    ("deaths", "deaths"),
    ("mob_kills", "mobs"),
    ("player_kills", "pvp"),
    ("crafted", "craft"),          # items crafted
    ("walked", "walk"),            # km walked
    ("jumps", "jumps"),
    ("elytra", "fly"),             # km flown with elytra (/stats aviate_one_cm), added Dec 20
    ("bred", "bred"),              # animals bred (/stats), added Dec 20
    ("enchanted", "ench"),         # items enchanted (/stats), added Dec 20
    ("chests", "chest"),           # chests opened (/stats open_chest), added Dec 20
]
# Player of the Week: points for placing in these categories (1st = 5 points ... 5th = 1 point), deaths not counted
# (the website works this out again from only the boxes it shows; keep these the same)
MVP_CATS = ["playtime", "diamonds", "mining", "mine_loot", "placed", "fishing", "mob_kills", "walked", "elytra", "bred", "enchanted", "chests"]
NEW_TOP = 10  # how many new players to list
# stats already saved under their own short names above
KNOWN_STATS = {"play_time_minutes", "deaths", "mob_kills", "player_kills", "fish_caught",
               "blocks_mined", "items_crafted", "walked_km", "jumps"}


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
        # page through 500 at a time so players past rank 500 (often brand-new ones) are found too
        for page in range(20):
            got = entries(get("%s?from=%d&to=%d" % (path, page * 500 + 1, page * 500 + 500)))
            new = 0
            for e in got:
                n = e.get("name")
                if isinstance(n, str) and n and n.lower() not in names:
                    names[n.lower()] = n
                    new += 1
            if len(got) < 500 or new == 0:
                break
    return names


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _load_blocks():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "blocks.txt")) as fh:
            return {l.strip() for l in fh if l.strip() and not l.startswith("#")}
    except OSError:
        return set()


BLOCKS = _load_blocks()


def mc_stats(name):
    """Numbers from Minecraft's own /stats: blocks placed (Minecraft has no single stat for it, so add up the
    'used' stat of every block item), elytra km, animals bred, items enchanted, chests opened."""
    d = get("/stats/" + urllib.parse.quote(name))
    st = (d or {}).get("stats") if isinstance(d, dict) else None
    if not isinstance(st, dict):
        return {}
    out = {}
    used = st.get("minecraft:used")
    if BLOCKS and isinstance(used, dict):
        out["placed"] = sum(int(v) for k, v in used.items() if k.split(":")[-1] in BLOCKS and num(v) is not None)
    cu = st.get("minecraft:custom")
    if isinstance(cu, dict):
        def c(k):
            return num(cu.get("minecraft:" + k)) or 0
        out["fly"] = round(c("aviate_one_cm") / 100000, 2)
        out["bred"] = c("animals_bred")
        out["ench"] = c("enchant_item")
        out["chest"] = c("open_chest")
    return out


def profile(name):
    d = get("/players/" + urllib.parse.quote(name))
    if not isinstance(d, dict):
        return None
    st = d.get("stats") or {}
    pt = d.get("playtime") or {}
    dia = d.get("diamonds") or {}
    fi = d.get("fishing") or {}
    mi = d.get("mining") or {}

    def rare(x):
        r, e = num(x.get("rare")), num(x.get("epic"))
        return None if r is None and e is None else (r or 0) + (e or 0)

    p = {
        "name": d.get("name") or name,
        "first_joined": num(d.get("first_joined")),
        "play": num(pt.get("active_minutes")),
        "tplay": num(pt.get("total_minutes")),
        "afk": num(pt.get("afk_minutes")),
        "dia": num(dia.get("total")),
        "fish": num(st.get("fish_caught")),
        "floot": num(fi.get("total")),
        "frare": rare(fi),
        "fepic": num(fi.get("epic")),
        "mined": num(st.get("blocks_mined")),
        "mloot": num(mi.get("total")),
        "mrare": rare(mi),
        "mepic": num(mi.get("epic")),
        "deaths": num(st.get("deaths")),
        "mobs": num(st.get("mob_kills")),
        "pvp": num(st.get("player_kills")),
        "craft": num(st.get("items_crafted")),
        "walk": num(st.get("walked_km")),
        "jumps": num(st.get("jumps")),
    }
    p.update(mc_stats(d.get("name") or name))
    # also record any other number stats (e.g. new ones added to the API later), so they can be used later
    extra = {k: v for k, v in st.items() if k not in KNOWN_STATS and num(v) is not None}
    if extra:
        p["x"] = extra
    return {k: v for k, v in p.items() if v is not None}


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
    # a stat the starting snapshot doesn't have yet (newly added) only shows from the week after
    have = set()
    for b in base.values():
        have.update(b.keys())
    for key, c in cur.items():
        if key in BLOCK:
            continue
        b = base.get(key)
        for cat, field in CATS:
            if field not in have:
                continue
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
            if isinstance(delta, float):
                delta = round(delta, 1)
            if delta > 0:
                res[cat].append((delta, c["name"]))
    out = {}
    for cat, rows in res.items():
        rows.sort(key=lambda r: (-r[0], r[1].lower()))
        out[cat] = [{"name": n, "value": v} for v, n in rows[:TOP]]

    # Player of the Week: add up placing points across MVP_CATS
    pts = {}
    for cat in MVP_CATS:
        for i, r in enumerate(out.get(cat, [])):
            pts[r["name"]] = pts.get(r["name"], 0) + (TOP - i)
    mvp = sorted(pts.items(), key=lambda r: (-r[1], r[0].lower()))
    out["mvp"] = [{"name": n, "value": v} for n, v in mvp[:TOP]]

    # New players: everyone whose first join is inside this week (value = first join time in ms)
    new = [(c["first_joined"], c["name"]) for k, c in cur.items()
           if k not in BLOCK and isinstance(c.get("first_joined"), (int, float)) and c["first_joined"] >= base_ms]
    new.sort(key=lambda r: (r[0], r[1].lower()))
    out["new_players"] = [{"name": n, "value": v} for v, n in new[:NEW_TOP]]
    out["new_players_count"] = len(new)
    return out


def write_json(path, obj):
    with open(path, "w") as fh:
        json.dump(obj, fh, separators=(",", ":"))


def archive(report):
    """Keep a copy of every published report in data/weekly/<from>.json (+ index.json), so the site can score
    Player of the Week predictions for past weeks."""
    os.makedirs(os.path.join("data", "weekly"), exist_ok=True)
    write_json(os.path.join("data", "weekly", report["from"] + ".json"), report)
    weeks = sorted(f[:-5] for f in os.listdir(os.path.join("data", "weekly")) if f[:4].isdigit() and f.endswith(".json"))
    write_json(os.path.join("data", "weekly", "index.json"), {"weeks": weeks})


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
        archive(report)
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
