#!/usr/bin/env python3
"""
Posts to Discord when someone gets a name color or particle effect on xinabox SMP.

Every run it:
  1. reads every tracked cosmetic copy and its owner history from the API (/track/<id>),
  2. compares it with data/announce-state.json from the last run,
  3. posts a message for each new copy (found / caught / got) and each new owner of a copy (traded),
  4. saves the new state.

The very first run (no state file yet) only records what everyone already owns and posts nothing.
Only uses Python's standard library. The webhook link comes from the DISCORD_WEBHOOK secret.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("API_BASE", "https://api.xinabox.net").rstrip("/")
WEBHOOK = os.environ.get("DISCORD_WEBHOOK", "").strip()
STATE = os.path.join("data", "announce-state.json")
THROTTLE = 0.3            # seconds between API requests (limit is 120 a minute)
MAX_AGE_MS = 24 * 3600 * 1000  # ignore anything older than a day (stops old history being announced)
MAX_POSTS = 100           # safety limit per run

# Same hiding rules as the website
HIDE = {"zorroranchname", "blackname", "lightpurplename", "candycanename", "eqtn", "winter1",
        "falltricolor", "coraltest", "mosstest", "oceantest"}
BLOCK = {"enferie"}                     # players never announced (lowercase)
ONLY = {"underwatername": {"cadaver"}}  # items only announced for these players
CATEGORIES = {"name-color", "particle"}


def get(path, tries=4):
    for _ in range(tries):
        try:
            req = urllib.request.Request(API + path, headers={"User-Agent": "xinabox-announcer/1.0", "Accept": "application/json"})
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
    raise RuntimeError("API not reachable: " + path)


def as_list(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for k in ("entries", "cosmetics", "items", "data", "results"):
            if isinstance(obj.get(k), list):
                return obj[k]
    return []


def colour(c):
    """Embed sidebar colour from the cosmetic's colours."""
    for v in (c.get("icon_color"), c.get("display"), c.get("value"), c.get("name")):
        m = re.search(r"#([0-9A-Fa-f]{6})", str(v or ""))
        if m:
            return int(m.group(1), 16)
    return 0xFFAA00


def face(name):
    n = name if re.fullmatch(r"[A-Za-z0-9_]{3,16}", name or "") else "MHF_Steve"  # Bedrock names (".name") get Steve
    return "https://mc-heads.net/avatar/%s/64" % urllib.parse.quote(n)


def item_name(c):
    return str(c.get("display_plain") or re.sub(r"<[^>]+>", "", str(c.get("name") or c.get("id"))))


def how(c):
    """How a brand-new copy was obtained, from the cosmetic's note."""
    note = str(c.get("note") or "")
    low = note.lower()
    if "mining" in low:
        return "⛏️", "found the **%s** while mining!"
    if "fishing" in low:
        return "🎣", "caught the **%s** while fishing!"
    icon = "✨" if c.get("category") == "particle" else "🎨"
    if note:
        return "🎁", "got the **%s**! (" + note.replace("%", "%%") + ")"
    return icon, "got the **%s**!"


def allowed(c, player):
    k = str(player or "").lower()
    if not k or k in BLOCK:
        return False
    if c["id"] in ONLY and k not in ONLY[c["id"]]:
        return False
    return True


def read_all():
    """{cosmetic id: {"c": cosmetic, "copies": {copy number: [owner names...], ...}, "since": {...}}}"""
    cos = as_list(get("/cosmetics?from=1&to=500"))
    out = {}
    for c in cos:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        cid = c["id"]
        if cid in HIDE or c.get("category") not in CATEGORIES or c.get("tracked") is False:
            continue
        if re.search("spruce", cid + " " + str(c.get("name")), re.I):
            continue
        t = get("/track/" + urllib.parse.quote(cid))
        if not isinstance(t, dict):
            continue
        copies = {}
        for cp in t.get("copies") or []:
            num = cp.get("number")
            hist = [o for o in (cp.get("owners") or []) if isinstance(o, dict) and o.get("name")]
            if num is None:
                continue
            copies[str(num)] = [{"name": o["name"], "since": o.get("since") or 0} for o in hist]
        out[cid] = {"c": c, "copies": copies, "total": t.get("total")}
    return out


def events(now_data, old, now_ms):
    ev = []
    for cid, d in now_data.items():
        c, was = d["c"], old.get(cid)
        for num, hist in d["copies"].items():
            prev = None if was is None else was.get(num)
            start = 0 if prev is None else len(prev)
            for i in range(start, len(hist)):
                o = hist[i]
                if now_ms - (o["since"] or 0) > MAX_AGE_MS:
                    continue
                if i == 0:
                    if not allowed(c, o["name"]):
                        continue
                    icon, text = how(c)
                    ev.append({"c": c, "num": num, "total": d["total"], "to": o["name"], "since": o["since"],
                               "text": "%s **%s** %s" % (icon, o["name"], text % item_name(c))})
                else:
                    a, b = hist[i - 1]["name"], o["name"]
                    if a.lower() == b.lower() or not allowed(c, b):
                        continue
                    if a.lower() in BLOCK:
                        text = "%s **%s** got the **%s**!" % ("✨" if c.get("category") == "particle" else "🎨", b, item_name(c))
                    else:
                        text = "🔁 **%s** was traded from **%s** to **%s**" % (item_name(c), a, b)
                    ev.append({"c": c, "num": num, "total": d["total"], "to": b, "since": o["since"], "text": text})
    ev.sort(key=lambda e: e["since"])
    return ev


def embed(e):
    foot = "Copy #%s" % e["num"] + (" of %s" % e["total"] if e.get("total") else "")
    out = {"description": e["text"], "color": colour(e["c"]), "thumbnail": {"url": face(e["to"])},
           "footer": {"text": foot}}
    if e.get("since"):
        out["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(e["since"] / 1000))
    return out


def post(embeds):
    body = json.dumps({"username": "xinabox SMP", "embeds": embeds, "allowed_mentions": {"parse": []}}).encode()
    for _ in range(4):
        req = urllib.request.Request(WEBHOOK, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "xinabox-announcer/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30):
                pass
            time.sleep(1.5)
            return
        except urllib.error.HTTPError as err:
            if err.code == 429:
                time.sleep(10)
                continue
            raise
    raise RuntimeError("Discord kept rate limiting")


def main():
    now = read_all()
    if len(now) < 5:
        print("Found too few cosmetics (%d). Stopping so nothing wrong gets saved." % len(now))
        sys.exit(1)
    # saved state: {cosmetic id: {copy number: [owner names in order]}}
    state = {cid: {n: [o["name"] for o in h] for n, h in d["copies"].items()} for cid, d in now.items()}
    old = None
    if os.path.exists(STATE):
        with open(STATE) as fh:
            old = json.load(fh)
    if old is None:
        print("First run: recorded %d cosmetics, nothing announced." % len(now))
    else:
        ev = events(now, old, int(time.time() * 1000))
        print("%d new event(s)." % len(ev))
        for e in ev:
            print(" -", re.sub(r"\*\*", "", e["text"]))
        if ev:
            if not WEBHOOK:
                print("No DISCORD_WEBHOOK secret set, so nothing was posted.")
            elif len(ev) > MAX_POSTS:
                print("Too many events at once (%d). Not posting, to avoid spamming the channel." % len(ev))
            else:
                for i in range(0, len(ev), 10):  # Discord allows 10 embeds per message
                    post([embed(e) for e in ev[i:i + 10]])
    if old != state:
        os.makedirs("data", exist_ok=True)
        with open(STATE, "w") as fh:
            json.dump(state, fh, separators=(",", ":"), sort_keys=True)
        print("Saved state.")


if __name__ == "__main__":
    main()
