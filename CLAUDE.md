# xinabox SMP website

Website for the xinabox Minecraft SMP: name colors, particle effects, leaderboards, weekly report, player lookup, player IDs.
Live at https://willbobbob.github.io/xinaboxsmp/ (GitHub Pages, branch `main`, repo root). Owner: willbobbob (Admin on the site).

## How to work with me
- Make the change, commit it and push to `main` yourself. The site updates a minute or two after the push.
- Give short, step-by-step instructions when I need to do something myself.
- Never ask me to paste passwords, tokens or webhook links into chat.
- Test changes before pushing (open index.html in a browser, check the console for errors).

## Files
- `index.html`: the whole site in one file (HTML, CSS, JS, Minecraft font embedded as base64). No build step.
- `scripts/weekly.py` + `.github/workflows/weekly.yml`: weekly report. Saves a stats snapshot of every player in `data/` daily (15:17 UTC) and on Sundays 04:05/05:05 UTC; writes `weekly.json` each Sunday 12am US Eastern. First report: Sunday Dec 13, 2026. Records ~20 categories; which ones show is chosen in index.html (boxes with no rows are skipped). Player of the Week is worked out on the site from only the shown boxes (1st 5 pts ... 5th 1; `MVP_SKIP`: deaths, new players don't count), with a small "1st: 5 pts, 2nd: 4..." note next to "Week of ...". Blocks Placed (`placed`, added Dec 13, first shows Dec 20) = each player's `/stats` minecraft:used summed over block items in `scripts/blocks.txt` (from PrismarineJS minecraft-data); reading /stats doubles the run time (~16 min, timeout 40). Since Dec 20 the same /stats read also records Elytra Flown (`elytra`, aviate_one_cm in km), Animals Bred (`bred`), Items Enchanted (`enchanted`) and Chests Opened (`chests`, open_chest); their Dec 20 starting values were filled in on Sunday Dec 20 ~7pm ET. From the Dec 27 report on, the shown boxes are POTW, Playtime, Diamonds, Mined, Mining Rolls (`mine_loot`, all mining loot rolls), Placed, Fished, Mob Kills, Walked, Elytra, Bred, Enchanted, Chests (13 boxes); Deaths and Items Crafted only show on the Dec 20 report. A `WEEKLY` row can have a 4th value `"until:DATE"` / `"from:DATE"` (compared with the report's `from` date, `wOn()`), so old reports keep their boxes and points.
- `scripts/announce.py` + `.github/workflows/announce.yml`: Discord announcer. Posts when someone finds (mining), catches (fishing), gets, or trades a name color / particle. Uses the `DISCORD_WEBHOOK` repo secret. State in `data/announce-state.json`. Has a manual "Send a test message" option. GitHub's 10-minute schedule is unreliable; a free timer (cron-job.org) could trigger it if needed.
- `scripts/leaders.py` + `.github/workflows/leaders.yml`: "Most #1 Spots". Daily 09:41 UTC reads every player's `/stats/<name>` (~7 min), counts how many vanilla stat leaderboards each player is #1 on (ties all count), writes `leaders.json`. Shown as Leaderboards > Server > Most #1 Spots (click a count to list the stats with values). The "#1 spots" row in Player Lookup was removed Dec 17.
- `scripts/online.py` + `.github/workflows/online.yml`: "Played today" + "Max players today". Each run checks `/server` every 30 s for ~5 h 45 min and queues the next run at its start (hourly schedule `23 * * * *` restarts the chain if it stops; a pending run getting "cancelled" in the Actions list is normal). Days are 12am-12am US Eastern. Writes `today.json` (last 7 days, `players: {name: [first seen, last seen]}`) to the `online-log` branch as a single replaced commit; the site reads it from raw.githubusercontent.com (up to ~5 min cache). Shown by hovering the small "stats" button next to the online count (merged with who's online now); the player list is one column that scrolls (`.ostl`). It also starts the weekly report workflow at 12:05am ET each Sunday (once; `weekly_sent` in today.json), because GitHub's own schedule can run hours late.
- Daily / Weekly / Monthly Diamonds (Net) (Leaderboards > Server): online.py also saves everyone's `/dia` total at 12am ET each day to `dia.json` on the `online-log` branch (keeps this month + this week; earlier days seeded from `data/snap-*.json`, `t` null). The site (`diaNet`) = live `/dia` minus the total at 12am ET today / last Sunday / the 1st; if that day is missing it uses the next saved day and says "Counting since ...". Only players whose total changed are listed; gains green (`.lv.pos`), losses red (`.lv.neg`).
- Python scripts use the standard library only. Both workflows pull --rebase before pushing.

## Data source
My brother's read-only API: https://api.xinabox.net (CORS open, 120 requests/min, pages `?from=1&to=500`).
- `/cosmetics`, `/cosmetics/owners`, `/track/<id>` (every copy with owner history; Fade copies have `detail: "Fade: 38%"`)
- `/players/<name>`, `/ids` (join order with correct `first_joined`; the profile's `first_joined` can be wrong), `/stats/<name>`, `/stats/top/<category>/<stat>`
- `/playtime` (skips some players, e.g. UghElise; the site fills gaps with Minecraft's `play_time` stat = /stats play_one_minute), `/dia`, `/fishing?tier=`, `/mining?tier=`
- The site also has a built-in backup list of colors (`COLORS` in index.html) if the API is down.

## Things to edit in index.html (search for "EDIT HERE")
- `COLORS`: backup color list.
- `TRACK_ADD`: colors that are in the API's `/track/<id>` but not in `/cosmetics` yet (empty now; Candy Cane is in /cosmetics since Dec 17). The site builds them from /track; once the API lists them, the entry is skipped and can be removed.
- Colors whose API `value` the site can't read (e.g. Sky `skyname`, value `{fade}`, Voting Reward) are drawn as a gradient of the letter colors in the API's `display` (`fromDisplay`).
- `PNOTE`: particle labels instead of the API note (Soul "Halloween", Crown of Lights "Hanukkah"); mining/fishing finds show "Mining"/"Fishing".
- Bans are automatic (Dec 21): `applyBans()` reads `/ids`, whose entries now have `banned` and `banned_until` (ms, null = forever; 69 banned then), gives them the BANNED role (overrides ALT, never staff) and drops it when a temp ban ends. `BANS` (UUIDs from `banned-players.json`, Dec 16) is only a backup if /ids stops sending `banned`; `BAN_ENDPOINTS` (/bans etc.) would win if the API ever adds one. Names aren't stored in code, so slur usernames never end up there.
- `NEWS`: posts on the News page (optional `tag:"BREAKING NEWS:"` = red label before the title) (small "News" button left of the smaller "Theme" button, top right; opens the `p-news` panel, click again to go back). Newest first: `{date,title,text}`, optional `link:["text","tab"]` (clickable, opens that tab), optional `head:"Name"` (head + white name before `text`), or `lines:[[{h:"Eli69"},": text",{n:"Eli69",c:"pat:orename:94"}],...]` (`h` = head + white name, mc-heads.net) to show names in a color on a gray in-game inventory-slot box (`.nwn`, #8B8B8B). Sky #206 in the Dec 17 post uses the real Sky palette.
- `WEEKLY`: which weekly report boxes show (true/false) and their order.
- `ROLES`: name tags. OWNER dark red (xinabox), ADMIN &c red (willbobbob), MOD &5 purple (dancingfire9, jonnyballgame, eli69, roboman00, alvii_), BANNED small gray tag + gray name/head (enferie, obfuscations, occasioned, yzedeka, joshewaa, cienega), ALT small gray tag (crucifix, pvp_dojo, znzc, p_ug, disguisal, vniu, combosses, momz, tuhh). Names lowercase.

## Site rules
- Hidden colors: the ids in `HIDE`. Particles in `HIDE_UNTIL_OWNED` (snowfallparticle) stay hidden until someone owns one. Items without a date show "Oct 2026".
- Enferie (my alt) is shown on the site, with the Banned tag. weekly.py and announce.py still hide Enferie.
- Fade: one card; each copy's own pattern is drawn from its % (formula and color strip `FADEBAR` in index.html, matched to xinabox.farlow.fun).
- Copies: `loadCopies()` reads `/track/<id>` for every tracked name color; owners holding 2+ copies get a small gray "(×N)" after their name (color owner list, owner view, Player Lookup hover), plus "N copies held by M players" under the color. `MULTI_STYLE` = "text" (also "badge"/"stack"). Pattern/Fade colors already list each copy.
- Player Lookup: gold trophy tags for most name colors / most particle effects (ties all get it), plus a gold "N Legendary Colors" tag for anyone owning at least one (from each color's API `rarity`), a diamond-colored "#N Diamonds" tag for the top 10 of `/dia`, and a green "#N Playtime" tag for the top 10 of total playtime (same ranking as the playtime row).
- Tier List tab: type a name, drag colors into S/A/B/C/D/F (mouse drag; phone = hold ~250ms then drag; or tap color then tap tier; keys S-F / U; "Show color names" button swaps the username for each color's name). Saved per browser in localStorage `tierlist`, by color name. `TIER_EXTRA` adds colors to the tier list only (for colors not in the API yet; empty now). Player Tier List is HIDDEN for now (`SHOW_PLAYER_TIER = false`; set true to bring it back). Tiny faint top-right text button (`.tmode`) switches to a Player Tier List and back (players with `TIER_MIN_PLAY` = 300 min / 5 h playtime or more, from /playtime, most playtime first; saved separately as `pt`; `TIER_SKIP` leaves players out).
- Ore Pattern Tier List: tiny faint top-right button "Ore pattern tier list" (`#tore`, next to the hidden player one) switches the Tier List to all Ore patterns #1-#256, each drawn as the username in that pattern with a small "#N" ("Show pattern numbers" swaps to "Ore #N"). Saved separately as `ot`; mode `o`.
- Wheel tab (HIDDEN for now: `SHOW_WHEEL = false`; set true to bring it back): canvas spin wheel. Modes: name colors, players (same pool as the Player Tier List: `playerPool()`), custom entries (one per line). "Choose entries" toggles what's on the wheel; "Remove from wheel" button after a spin, or auto-remove checkbox; "Put everything back"; spin time slider 1-20 s. Saved per browser in localStorage `wheel`.
- Online count next to the title: mcstatus.io (backup mcsrvstat.us) for `SERVER` = xinabox.net.
- Pattern colors (Ore `orename`, Stone `stonename`, Sky `skyname` 256 colors from the server's `plugins/SMPCore/Cosmetics/config.yml`, sent Dec 21; Sky isn't in /track yet, so owners' patterns come from `PAT_KNOWN` (eqtn #206) until it is): each copy has `detail: "Pattern: #48"`; letter i uses `PAL_RAW[id][(pattern-1+i) % length]` (Ore 256 colors, Stone 1000; copied from xinabox.farlow.fun). Cards show pattern #100 (same as the API's display). Clicking the color shows a pattern picker (any #; can be turned off per color in `PAT_PICKER`, which then just says "N patterns") and each owner's own pattern; Player Lookup shows each copy's pattern.
- The Username previewer remembers its name per browser (localStorage `previewName`).
- Rarity (API `rarity`) shows in `RCOL` colors only when you click a particle or a name color (not on the cards).
- Player heads come from mc-heads.net (Bedrock "." names get Steve).

## Ideas not done yet
- Custom domain (needs a CNAME in repo Settings > Pages).
- "Bought from villager" announcements need my brother to add how each copy was obtained to the API.
- Switch the announcer to a more reliable timer (cron-job.org).
