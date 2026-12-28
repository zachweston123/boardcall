#!/usr/bin/env python3
"""Write today's surf call into every break guide (breaks/*.html) as plain text.

Run from the root of the live site repo; .github/workflows/break-calls.yml does,
each morning. The calls come from supabase/functions/break-calls, which works
them out for every break after the forecast cache is warmed.

Pages carry markers from build_break_pages.py and only the text between them is
touched, so the guide around a call never changes here. Everything is in the
markup, with no script needed to read it: search engines and AI tools see the
whole call. The one script on the page only hides a day once it's over.

A break missing from the feed keeps nothing rather than something old: its block
goes back to pointing at the app. If the feed itself is down or old, the script
exits non-zero and changes nothing.

    python3 scripts/build-break-calls.py [--feed file.json] [--require-today]
"""
import datetime as dt, html, json, pathlib, re, sys, urllib.request
from zoneinfo import ZoneInfo

FEED = "https://erzfcqlnezmufmtyejvv.supabase.co/functions/v1/break-calls"
APP = "https://apps.apple.com/us/app/boardcall-surf-report-tides/id6798369030?pt=128972342&amp;ct=break_call&amp;mt=8"
PAGES = pathlib.Path("breaks")
WORD = {"fire": "Well worth going", "fun": "Worth going", "marginal": "Only if you're keen", "skip": "Not worth going"}
RANK = {"fire": 3, "fun": 2, "marginal": 1, "skip": 0}
e = html.escape

LEARNER = {
    "the size is above this skill level": "the waves are too big",
    "this break doesn't suit this skill level": "this break isn't a place to learn",
    "an official warning for this beach": "there's an official warning for this beach",
    "official warnings for this beach couldn't be checked": "official warnings couldn't be checked this morning",
    "it's flat": "there's nothing to ride",
    "it's small": "there isn't enough wave to ride",
    "the wind": "the wind is making a mess of it",
}


def cap(s):
    return s[:1].upper() + s[1:]


def a(word):
    return ("an " if word[:1] in "aeiou" else "a ") + word


def day_name(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d:%A}, {d:%B} {d.day}"


def window(d):
    return f"around {d['from']}" if d["from"] == d["to"] else f"from {d['from']} to {d['to']}"


def surf_line(d):
    if d["size"] == "flat":
        return "Flat."
    size, wind = cap(d["size"]), d["wind"]
    if wind == "glassy":
        s = f"{size} and glassy."
    elif wind.startswith("blown out"):
        s = f"{size} and blown out, with a {d['windKt']} knot{wind[9:]} wind."
    else:
        s = f"{size}, with {a(wind)} wind."
    if d["verdict"] != "skip":
        s += f" Best {window(d)}."
    return s


def boards_line(d):
    if d["verdict"] == "skip" or not d["boards"]:
        return None
    names = ["small-wave board" if b == "groveler" else b for b in d["boards"]]
    joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    return cap(a(joined)) + " suits this surf."


def day_html(d):
    rows = []
    if d["size"] != "flat":
        rows.append(("Size", f"About {d['faceFt']:g} ft faces ({d['faceFt'] / 3.28084:.1f} m)"))
        rows.append(("Swell", f"{d['periodS']} seconds, from the {d['swellFrom']}"))
    rows.append(("Wind", f"{d['windKt']} knots, from the {d['windFrom']}"))
    if d["tide"]:
        rows.append(("Tide", f"{d['tide']} {window(d).replace('from', 'at').split(' to ')[0]}" if d["from"] != d["to"] else f"{d['tide']} {window(d)}"))
    if d["waterF"] is not None:
        rows.append(("Water", f"{d['waterF']}°F ({round((d['waterF'] - 32) * 5 / 9)}°C)" + (f". {d['wetsuit']}" if d["wetsuit"] else "")))
    if b := boards_line(d):
        rows.append(("Board", b))
    learner = d["learner"]
    rows.append(("Learning?", "This could suit you, on a big soft board." if learner["ok"]
                 else f"Not this one: {LEARNER.get(learner['why'], 'the conditions are not good enough')}."))
    held = f" Held back by {d['heldBackBy']}." if d["heldBackBy"] and d["heldBackBy"].startswith(("the ", "an ")) else ""
    return (f'<div class="call-day" data-date="{d["date"]}"><h3>{day_name(d["date"])}</h3>'
            f'<p class="call-verdict"><span class="verdict verdict--{d["verdict"]}">{d["verdict"].capitalize()}</span> <strong>{e(WORD[d["verdict"]])}</strong></p>'
            f'<p class="call-line">{e(surf_line(d) + held)}</p>'
            + (f'<p class="call-warning"><strong>Safety:</strong> {e(d["warning"])}</p>' if d["warning"] else "")
            + "<dl>" + "".join(f"<div><dt>{k}</dt><dd>{e(v)}</dd></div>" for k, v in rows) + "</dl></div>")


# Hides days that are over, on the break's own clock, so a cached or missed page never shows an old call as today's.
HIDE = ("<script>(function(){var c=document.getElementById('call'),t;try{t=new Intl.DateTimeFormat('en-CA',{timeZone:c.dataset.zone}).format(new Date())}"
        "catch(x){return}var n=0;c.querySelectorAll('.call-day').forEach(function(d){if(d.dataset.date<t)d.hidden=true;else n++});"
        "if(!n){var p=document.createElement('p');p.textContent=\"This call has expired. The next one is on its way.\";"
        "c.insertBefore(p,c.querySelector('.call-day'))}})()</script>")


def current(call, now):
    """The days not yet over at the break."""
    today = now.astimezone(ZoneInfo(call["zone"])).date().isoformat()
    return [d for d in call["days"] if d["date"] >= today]


def block(name, call, now):
    n = e(name)
    days = current(call, now) if call else []
    get = f'<a class="btn btn--primary" href="{APP}">Get the call for your boards</a>'
    if not days:
        return (f'<section class="call" id="call"><h2>Is {n} good today?</h2><p>Boardcall checks {n} every morning and says whether '
                f"it's worth going, and which of your own boards to bring. Free on iPhone.</p>{get}</section>")
    built = dt.datetime.fromisoformat(call["at"].replace("Z", "+00:00")).astimezone(ZoneInfo(call["zone"]))
    ld = {"@context": "https://schema.org", "@type": "WebPage", "name": f"{name} surf report", "dateModified": call["at"][:19] + "Z"}
    return (f'<section class="call" id="call" data-zone="{e(call["zone"])}"><h2>Is {n} good today?</h2>'
            + "".join(day_html(d) for d in days)
            + f"<p>That's for an average intermediate surfer. The free Boardcall app works it out for your weight, your level and the boards you own.</p>{get}"
            + f'<p class="call-note">Worked out {built:%B} {built.day} at {built.hour % 12 or 12}:{built:%M}{"am" if built.hour < 12 else "pm"} local time. '
            + "Forecasts can't see crowds, rips or rocks, and warnings can change, so check with a lifeguard and look at the water first. "
            + 'Waves and wind: <a href="https://open-meteo.com/">Open-Meteo</a> (CC BY 4.0). Tides: NOAA. US warnings: National Weather Service.</p>'
            + HIDE + f'<script type="application/ld+json">{json.dumps(ld)}</script></section>')


def region_block(area, ids, names, calls, now):
    days = {i: current(calls[i], now)[0] for i in ids if i in calls and current(calls[i], now)}
    if not days:
        return ""
    dates = [d["date"] for d in days.values()]
    date = max(sorted(set(dates)), key=dates.count)
    # A list sends people somewhere, so it's stricter than a break's own page: nothing
    # overhead, and nothing under a warning, for a reader whose level we don't know.
    good = sorted(((i, d) for i, d in days.items()
                   if d["date"] == date and RANK[d["verdict"]] >= 2 and d["faceFt"] <= 7 and not d["warning"]),
                  key=lambda x: (-RANK[x[1]["verdict"]], -x[1]["faceFt"], x[1]["windKt"], names[x[0]]))[:8]
    title = f"<h2>Worth surfing in {e(area)}: {day_name(date)}</h2>"
    if not good:
        return f'<section class="call">{title}<p>Nothing here stands out for an average intermediate surfer. Each guide below has its own call and the reason.</p></section>'
    rows = "".join(f'<li><a href="/breaks/{i}.html"><strong>{e(names[i])}</strong></a> <span class="verdict verdict--{d["verdict"]}">{d["verdict"].capitalize()}</span><br>'
                   f'<span class="call-sub">{e(surf_line(d))}</span></li>' for i, d in good)
    return (f'<section class="call">{title}<ul class="call-list">{rows}</ul><p class="call-note">For an average intermediate surfer. '
            "Overhead surf, breaks under a warning, expert-only breaks and breaks with protective locals are left off this list. Look at the water before you paddle out.</p></section>")


def load():
    if "--feed" in sys.argv:
        return json.loads(pathlib.Path(sys.argv[sys.argv.index("--feed") + 1]).read_text())
    req = urllib.request.Request(FEED, headers={"accept": "application/json", "user-agent": "boardcall-site-builder (+https://boardcall.app)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def main():
    now, feed = dt.datetime.now(dt.timezone.utc), load()
    calls = feed["calls"]
    age = now - dt.datetime.fromisoformat(feed["builtAt"].replace("Z", "+00:00"))
    if len(calls) < 300:
        sys.exit(f"only {len(calls)} calls in the feed; changing nothing")
    if age > dt.timedelta(hours=12 if "--require-today" in sys.argv else 30):
        sys.exit(f"the feed is {age} old; changing nothing")
    done = plain = regions = 0
    fresh = set()
    for f in sorted(PAGES.glob("*.html")):
        t = f.read_text()
        if m := re.search(r'<!-- call:([a-z0-9-]+)\|([^|]*?) -->.*?<!-- /call -->', t, re.S):
            call = calls.get(m[1])
            body = block(html.unescape(m[2]), call, now)
            done += "call-day" in body
            plain += "call-day" not in body
        elif m := re.search(r'<!-- calls:([^|]*)\|([a-z0-9,-]*) -->.*?<!-- /call -->', t, re.S):
            names = {i: html.unescape(n) for i, n in re.findall(r'<li><a href="/breaks/([a-z0-9-]+)\.html"><strong>(.*?)</strong>', t[m.end():])}
            body = region_block(html.unescape(m[1]), [i for i in m[2].split(",") if i in names], names, calls, now)
            regions += bool(body)
        else:
            continue
        new = t[:m.start()] + m[0][:m[0].index("-->") + 3] + body + "<!-- /call -->" + t[m.end():]
        fresh.add(f.name)
        if new != t:
            f.write_text(new)
    if not done:
        sys.exit("no page took a call; are the markers missing?")
    sm = PAGES / "sitemap.xml"
    day = f"{now:%Y-%m-%d}"
    sm.write_text(re.sub(r"<loc>https://boardcall\.app/breaks/([^<]*)</loc>(?:<lastmod>[^<]*</lastmod>)?",
                         lambda m: f"<loc>https://boardcall.app/breaks/{m[1]}</loc>" + (f"<lastmod>{day}</lastmod>" if m[1] in fresh else ""), sm.read_text()))
    print(f"{done} breaks with a call, {plain} without, {regions} region lists")


if __name__ == "__main__":
    main()
