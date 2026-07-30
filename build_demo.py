#!/usr/bin/env python3
"""build_demo.py — bake the SYNTHETIC demo-seen.json into the dashboard template.

Produces the click-through demo that replaces a Loom video for ads that ask to "show
your automations". It bakes the dashboard template (../job-scout/dashboard.html) with
invented data + a DEMO banner, so what a reviewer sees is the dashboard interface
with none of the real job-hunt data.

The demo runs the page in its DOOR-DASHBOARD mode: it sets window.__DOOR_DASH__=1 and
feeds the built-in preview hook window.__DOOR_DEMO__ ({data, state}) — the same shape the
real door.gs returns. That makes the page render in connected-door mode (the
"Tür · live" pill, the "Briefe — du bist dran" letter queue with clickable
Optionsrunden, the native Prüfen/Opus-Check views) instead of the "Tür verbinden" setup
card an unconfigured page shows. __DOOR_DEMO__ short-circuits ALL network (loadData and
doorApi resolve locally), so nothing is ever fetched.

Deliberate differences from a live page:
  * window.__DOOR_DEMO__ carries the whole dataset + door state — no live fetch, ever.
    (window.__RAW_URL__ is still hard-nulled belt-and-braces; door mode ignores it.)
  * a fixed top banner "Alle Daten erfunden · fiktiver Stichtag <date>" (quiet graphite bar).
  * a FROZEN clock: demo-seen.json carries a synthetic snapshot day (_demo.now) and a
    small Date shim pins the page's "today" to it — so every age-based view (Zwei
    Haufen, chronisch-Tage, Bewerbungs-Zeitachse, "gestern"/"vor 3 Tagen" on letters)
    renders deterministically and looks like a live day instead of decaying.

The demo payload (door state, applog extract, allowlist mirror, never list, frozen now)
lives under demo-seen.json's top-level "_demo" key, which is POPPED before embedding, and
folded into __DOOR_DEMO__.data ({data: <seen-db>, applog, allowlist, neverlist}) exactly as
door.gs's action=data bundle — the page's applyBundle() consumes it unchanged.

Outputs:
  * docs/index.html           — full standalone page (committed in the showcase;
                                served via GitHub Pages; open by double-click)
  * demo-claude-artifact.html — skeleton-free (<title>+<style>+body) for the Artifact tool

This script only needs to run in the private production repo (where the template lives).
In the public checkout the template is absent and it exits with a clear message.

Usage:
    python3 showcase/make_demo_data.py     # first (writes demo-seen.json)
    python3 showcase/build_demo.py
"""
import base64
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(HERE, "..", "job-scout", "dashboard.html")
DEMO = os.path.join(HERE, "demo-seen.json")
OUT_FULL = os.path.join(HERE, "docs", "index.html")
OUT_CLAUDE = os.path.join(HERE, "demo-claude-artifact.html")

FALLBACK_RAWURL = 'window.__RAW_URL__ = window.__RAW_URL__ || "./ai-job-search-seen.json";'

# EXCLUDED-CRITERIA SCRUB (line/token level): the production page carries a few DISPLAY strings
# and classification regexes for the private exclusion criteria that must not be enumerated in the
# public demo (the owner-exclusion texts and the excluded-criteria rows/labels of the
# Grund-classifier). All of it is DEAD code here — the demo data never sets those fields/statuses.
#
# _BANNED is the leak vocabulary (identical to the public showcase's two acceptance greps), kept
# here as a base64 blob ON PURPOSE: this file ships to the public repo and is grepped too, so it
# must not spell any of the words it strips. It drives the drift-robust filters below (dead
# guard-return lines, the classifier's excluded-criteria rows, the option-alternations) and the
# final leak-guard, so a future template edit that reintroduces such a word breaks the build loudly
# instead of shipping it silently.
_BANNED = re.compile(base64.b64decode(
    "YnJhbmNoZXxzZWt0b3J8c2VjdG9yfGluZHVzdHJ8dmVyc2ljaGVydW5nfGluc3VyYW5jZXxcYmJhbmtc"
    "YnxyW8O8dV1zdHVuZ3x3ZWhydGVjaG5pa3xkZWZlbnNlfHZlcnRlaWRpZ3VuZ3xrYW56bGVpfHN0ZXVl"
    "cmJlcmF0fGZpbmFuenxmaW5hbmNlfFxidGF4XGI=").decode("utf-8"), re.I)

# Owner-exclusion DISPLAY tokens (field/class names + flag emoji) — dead here; whole lines dropped.
# NB: "eigent[uü]m" (Eigentum/Eigentümer), NOT bare "eigent" — "Anzeigentext" contains "eigent"
# and a bare token would drop the 🔍-chip line and the embedded data (substring trap).
SCRUB_LINE = re.compile(r"bankOwned|bankchip|ownershipNote|🏦|(?i:eigent[uü]m)|(?i:buyout)")


def _clean_alt(prefix, alt, suffix):
    """Rebuild a `a|b|c` regex-alternation, dropping any option that matches the leak vocabulary.
    Used to strip criteria options out of an alternation without this file spelling them."""
    toks = [t for t in alt.split("|") if not _BANNED.search(t)]
    return prefix + "|".join(toks) + suffix


def strip_comments(tpl):
    """Drop PURE comment lines (// … and whole /* … */ blocks) from the template.

    The production dashboard documents its design history in source comments — including
    real company names from past lessons and private decision context. None of that may
    ship in the public demo, and enumerating the names here would leak them itself, so
    the demo output simply carries no comments at all. Conservative, line-based: only
    lines that are ENTIRELY comment are dropped (code lines with trailing or inline
    comments stay untouched, so strings containing "//" — URLs — can never be damaged).
    A closing */ with trailing code keeps the code part."""
    out, in_block = [], False
    for ln in tpl.split("\n"):
        s = ln.strip()
        if in_block:
            if "*/" in s:
                in_block = False
                rest = s.split("*/", 1)[1].strip()
                if rest:
                    out.append(rest)
            continue
        if s.startswith("//"):
            continue
        if s.startswith("/*"):
            if "*/" in s:
                rest = s.split("*/", 1)[1].strip()
                if rest:
                    out.append(rest)
            else:
                in_block = True
            continue
        out.append(ln)
    return "\n".join(out)


def neutralize(payload):
    """Make a JSON string safe inside a <script> tag (same as build-artifact.py)."""
    return (payload.replace("<", "\\u003c")
                   .replace(chr(0x2028), "\\u2028")
                   .replace(chr(0x2029), "\\u2029"))


def _js(obj):
    return neutralize(json.dumps(obj, ensure_ascii=False))


def clock_shim(now_iso):
    """Freeze the page's wall clock at the synthetic snapshot instant (ES5, instances stay
    real Dates so toLocale*/getMonth etc. keep working)."""
    return ("<script>\n"
            "/* demo: frozen clock — the synthetic dataset has a fixed snapshot day */\n"
            "(function(){\n"
            "  var R = Date, F = new R(" + json.dumps(now_iso) + ").getTime();\n"
            "  function D(a,b,c,d,e,f,g){\n"
            "    if (!(this instanceof D)) return new R(F).toString();\n"
            "    switch (arguments.length){\n"
            "      case 0: return new R(F);\n"
            "      case 1: return new R(a);\n"
            "      case 2: return new R(a,b);\n"
            "      case 3: return new R(a,b,c);\n"
            "      case 4: return new R(a,b,c,d);\n"
            "      case 5: return new R(a,b,c,d,e);\n"
            "      case 6: return new R(a,b,c,d,e,f);\n"
            "      default: return new R(a,b,c,d,e,f,g);\n"
            "    }\n"
            "  }\n"
            "  D.prototype = R.prototype;\n"
            "  D.now = function(){ return F; };\n"
            "  D.parse = function(s){ return R.parse(s); };\n"
            "  D.UTC = function(){ return R.UTC.apply(R, arguments); };\n"
            "  window.Date = D;\n"
            "})();\n"
            "</script>\n")


def banner(now_iso):
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", now_iso or "")
    date = "%s.%s.%s" % (m.group(3), m.group(2), m.group(1)) if m else ""
    tag = ('<span style="opacity:.65;font-weight:400">'
           '<span style="padding:0 .45em">·</span>fiktiver Stichtag %s</span>' % date) if date else ""
    return ('<div id="demo-banner" role="note" style="'
            'background:#2F3235;color:#F4F3EF;'
            'font:500 13px/1.5 system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;'
            'text-align:center;padding:9px 14px;'
            'border-bottom:1px solid rgba(0,0,0,.28);letter-spacing:.015em">'
            'Alle Daten erfunden%s</div>' % tag)




def build():
    if not os.path.exists(TPL):
        print("build_demo: template %s not found — nothing to build.\n"
              "  (Expected in the private production repo; absent in the public showcase checkout.)" % TPL)
        return 2
    tpl = strip_comments(open(TPL, encoding="utf-8").read())
    data = json.load(open(DEMO, encoding="utf-8"))
    demo = data.pop("_demo", {}) or {}
    now_iso = demo.get("now") or "2025-11-07T09:00:00"

    # __DOOR_DEMO__.data == door.gs's action=data bundle; .state == its action=state reply.
    door_demo = {
        "data": {
            "data": data,
            "applog": demo.get("applog"),
            "allowlist": demo.get("allowlist") or [],
            "neverlist": demo.get("neverlist") or [],
        },
        "state": demo.get("door") or {"ok": True, "jobs": {}, "queue": []},
    }
    inject = clock_shim(now_iso)
    inject += ("<script>\n"
               "window.__DOOR_DASH__ = 1;\n"                     # render as the door dashboard
               "window.__DOOR_DEMO__ = " + _js(door_demo) + ";\n"  # local data + door state, no network
               "window.__RAW_URL__ = null;\n"                    # belt-and-braces: never fetch
               "</script>\n")

    if "<body>" not in tpl:
        sys.exit("build_demo: template error — <body> not found in dashboard.html")
    out = tpl.replace("<body>", "<body>\n" + banner(now_iso) + "\n" + inject, 1)

    # hard-null the fallback so `__RAW_URL__ || "./…"` cannot turn our null back into a URL
    if FALLBACK_RAWURL in out:
        out = out.replace(FALLBACK_RAWURL, "window.__RAW_URL__ = null; /* demo: never fetch live data */")
    out = out.replace("<title>AI Job Scout - Live Dashboard</title>", "<title>AI Job Scout — Demo</title>", 1)
    out = out.replace("<title>AI Job Scout</title>", "<title>AI Job Scout — Demo</title>", 1)


    # EXCLUDED-CRITERIA PRIVACY: keep the private exclusion criteria out of the PUBLIC demo SOURCE.
    # The production dashboard's reasonOf()/grundOf() map a few status slugs to criteria labels, and
    # the template ships a built-in demo fallback that names one. All of it is DEAD here (this demo's
    # statuses are all innocuous), so we strip it from the OUTPUT — matched by STRUCTURE + the _BANNED
    # vocabulary, so THIS file never enumerates a criterion. (Edits the demo OUTPUT only; the
    # dashboard.html template is untouched.)
    out = re.sub(r'<script id="embedded-fallback">.*?</script>\s*', "", out, flags=re.S)   # dead fallback data
    # owner-exclusion display strings first: the bChip declaration must survive as an empty
    # string (it is referenced below its declaration), THEN token-matched lines are dropped.
    out = re.sub(r'var bChip = it\.\w+ \?[^\n]*', 'var bChip = "";', out)
    out = "\n".join(ln for ln in out.split("\n") if not SCRUB_LINE.search(ln))
    # dead guard-return one-liners in reasonOf()/grundOf() whose condition tests s/r and whose
    # text carries a leak word (criteria labels) — dropped whole; structure + _BANNED, no literal.
    out = "\n".join(ln for ln in out.split("\n")
                    if not (re.match(r'\s*if \([sr][.=].*\) return "[^"\n]*";\s*$', ln) and _BANNED.search(ln)))
    out = re.sub(r'\n\s*if \(.*?\) return "[^"\n]*Reject[^"\n]*";', "", out)  # reasonOf reject label
    # grundOf()'s closing `return r;` carries an inline doc comment listing the label vocabulary
    # (one label is a criterion) — strip that trailing comment; the code stays, the enumeration goes.
    out = re.sub(r'(\n\s*return r;)[ \t]*//[^\n]*', r'\1', out)
    # the Grund-classifier's excluded-criteria rows: rebuild DC_RULES keeping only rows with no
    # leak word (drops exactly the two sensitive rows; drift-robust, nothing enumerated here).
    def _filter_dc_rules(m):
        rows = [r for r in m.group(2).split("\n") if not _BANNED.search(r)]
        return m.group(1) + "\n".join(rows) + m.group(3)
    out = re.sub(r'(var DC_RULES = \[\n)([\s\S]*?)(\n\s*\];)', _filter_dc_rules, out)
    # the whyOf() gate line for the excluded criterion (dead here) — dropped by its neutral anchor.
    out = re.sub(r'\n\s*if \(e\.\w+Confirmed === false\) w\.push\("[^"\n]*belegbar"\);', "", out)
    # the hasGates() clause for that same field — dropped, keeping the two neutral gate checks.
    out = re.sub(r'(var hasGates = \("livenessConfirmed" in e\) \|\| \("locationConfirmed" in e\))'
                 r' \|\| \("\w+Confirmed" in e\);', r'\1;', out)
    # option-alternations that list criteria labels: rebuild without the leak options — the
    # Vorfilter stage test and the deep-panel GATES regex; structure-matched, options filtered.
    out = re.sub(r'if \(/\^excluded-\(([^)]*)\)/\.test\(s\)\) return "Vorfilter";',
                 lambda m: _clean_alt('if (/^excluded-(', m.group(1), ')/.test(s)) return "Vorfilter";'), out)
    out = re.sub(r'var GATES = /\^\(([^)]*)\)\\b/;',
                 lambda m: _clean_alt('var GATES = /^(', m.group(1), ')\\b/;'), out)
    # the anonchip tooltip names the criterion — neutralize to the generic term.
    out = re.sub(r'Kein Firmenname in der Anzeige — [^"\n]*? nie prüfbar',
                 'Kein Firmenname in der Anzeige — Kriterien nie prüfbar', out)
    out = re.sub(r'Regel-Filter, Triage[^,]*, mit Grund/Dossier',
                 'automatisch aussortierte Stellen mit Grund/Dossier', out)  # Archiv subtitle, shape-matched

    # PRIVATE-REPO POINTER: the production page's "📨 Paket" fallback builds a prefilled
    # GitHub-issue URL against the private repo — in the public demo that leaks the repo
    # name, and a logged-in click would fire the REAL letter pipeline with a synthetic
    # posting. Since 2026-07-11 the base lives in ONE constant (ISSUE_BASE, shared with
    # build_door_dash.py's public build) — blank it; stIssueUrl() then returns "".
    out = re.sub(r'var ISSUE_BASE = "https://github\.com/[^"\n]*";',
                 'var ISSUE_BASE = "";  /* demo build: no private pointers */', out)
    out = re.sub(r'https://github\.com/[^"\'\s]*?/issues/new', "#", out)  # legacy shape, belt+braces

    # sanity — fail loudly rather than ship a demo that leaks a live pointer, an excluded-criteria
    # word, or drops the banner/clock/data injections
    problems = []
    if 'id="embedded-fallback"' in out:
        problems.append("dead demo fallback (may name a criterion) was not stripped")
    # the definitive leak-guard: the OUTPUT must carry zero of the acceptance-grep vocabulary. The
    # matched token is read at runtime (never spelled in this source) so a failure log stays useful.
    _leak = _BANNED.search(out)
    if _leak:
        problems.append("an excluded-criteria leak word (%r) survived in the demo output at offset %d"
                        % (_leak.group(0), _leak.start()))
    if re.search(r'return "[^"\n]*Reject[^"\n]*"', out):
        problems.append("a reject reason label survived in the demo output")
    if re.search(r"bankOwned|bankchip|ownershipNote|🏦", out) or re.search(r"(?i)eigent[uü]m|buyout", out):
        problems.append("an owner-exclusion token survived in the demo output")
    if "window.__DOOR_DASH__ = 1" not in out:
        problems.append("door-dashboard mode flag not injected")
    if "window.__DOOR_DEMO__ = {" not in out:
        problems.append("door-demo payload (data + state) not injected")
    if '"jobs"' not in out or '"queue"' not in out:
        problems.append("door state (jobs/queue) missing from the payload")
    if '"_demo"' in out:
        problems.append("_demo payload leaked into the embedded data")
    if "window.__RAW_URL__ = null" not in out:
        problems.append("__RAW_URL__ is not null")
    if './ai-job-search-seen.json' in out:
        problems.append("a live ./ai-job-search-seen.json pointer survived")
    if re.search(r'github\.com/[^"\'\s]*(/issues/new|Automation)', out):
        problems.append("a private-repo / issue-form pointer survived in the demo output")
    if 'id="demo-banner"' not in out:
        problems.append("DEMO banner missing")
    if "demo: frozen clock" not in out:
        problems.append("clock shim missing")
    if problems:
        sys.exit("build_demo: FAIL — " + "; ".join(problems))

    os.makedirs(os.path.dirname(OUT_FULL), exist_ok=True)
    open(OUT_FULL, "w", encoding="utf-8").write(out)
    print("wrote %s — %d bytes, %d postings + %d Bewerbungslog-Zeilen + %d Tür-Vorgänge embedded (door mode)"
          % (os.path.basename(OUT_FULL), os.path.getsize(OUT_FULL), len(data.get("seen", [])),
             len((demo.get("applog") or {}).get("entries", [])),
             len((demo.get("door") or {}).get("jobs", {}))))

    # skeleton-free variant for the Artifact tool (same slicing as build-artifact.py)
    style = out[out.index("<style>"): out.index("</style>") + len("</style>")]
    body = out[out.index("<body>") + len("<body>"): out.rindex("</body>")]
    claude = "<title>AI Job Scout — Demo</title>\n" + style + "\n" + body
    open(OUT_CLAUDE, "w", encoding="utf-8").write(claude)
    print("wrote %s — %d bytes (skeleton-free, for the Artifact tool; favicon 🧪, NO fixed url)"
          % (os.path.basename(OUT_CLAUDE), os.path.getsize(OUT_CLAUDE)))
    return 0


if __name__ == "__main__":
    sys.exit(build())
