#!/usr/bin/env python3
# Excerpt from the private production repo (as of 2026-07) — for illustration only.
"""
criteria_loader.py — loads the PRIVATE evaluation bundle from the environment (NOT from git).

Why: the employer blacklist, criteria exclusions, the full "Stelle:" exclusion ruleset, and the
applicant's personal profile must NOT land on GitHub. They live ONLY in the env var `JOBSCOUT_CRITERIA_B64`
(base64 of a JSON object), which the user sets in the Cloud-Umgebung's "Umgebungsvariablen" field
(same place as the GDRIVE_* vars). This file — which IS committed — contains the loading mechanism
ONLY: no names, no criteria, no profile.

Bundle JSON shape (decoded from JOBSCOUT_CRITERIA_B64):
  {
    "employer_blacklist": [ {"re": "\\\\bexamplecorp\\\\b", "label": "ExampleCorp"}, ... ],  # for the 0-token prefilter
    "criteria_md": "<full exclusion ruleset prose: excluded criteria (kept private), named companies,
                     rotation pattern, anonymous employers, internal-AI mitigation, roles, seniority,
                     standort, methodik>",
    "profile_md":  "<personal profile for fit-scoring>"
  }

FAIL-SAFE (critical): if the env var is missing/empty/malformed, load() returns present=False and
EMPTY criteria. Callers MUST then NOT silently include anything — they downgrade affected results to
`unverified-CRITERIA-MISSING` with a loud, visible note (see prefilter.py / the workflow). This way a
missing bundle can never silently let an excluded employer/criterion through as a "match".

Usage:
  import criteria_loader; b = criteria_loader.load()
  python3 job-scout/criteria_loader.py --emit   # prints {present, criteria_md, profile_md} (no employer regexes)
  python3 job-scout/criteria_loader.py --status  # one-line status for the run log
"""
import os, sys, json, base64

ENV_VAR = "JOBSCOUT_CRITERIA_B64"
MISSING_BANNER = ("PRIVATE AUSSCHLUSSKRITERIEN NICHT GELADEN (JOBSCOUT_CRITERIA_B64 fehlt/ungueltig) "
                  "- Arbeitgeber/Kriterien wurden NICHT geprueft. Treffer NICHT als geprueft behandeln.")


def load():
    """Return {present, employer_blacklist, criteria_md, profile_md, error}. Never raises."""
    empty = {"present": False, "employer_blacklist": [], "criteria_md": "", "profile_md": "", "error": None}
    raw = os.environ.get(ENV_VAR, "").strip()
    if not raw:
        empty["error"] = "env var not set"
        return empty
    try:
        data = json.loads(base64.b64decode(raw).decode("utf-8"))
    except Exception as e:
        empty["error"] = "decode/parse failed: " + str(e)
        return empty
    if not isinstance(data, dict):
        empty["error"] = "bundle is not a JSON object"
        return empty
    bl = data.get("employer_blacklist") or []
    # accept either [{"re","label"}] or a plain ["examplecorp", ...] list
    norm = []
    for item in bl:
        if isinstance(item, dict) and item.get("re"):
            norm.append({"re": item["re"], "label": item.get("label", item["re"])})
        elif isinstance(item, str) and item:
            norm.append({"re": r"\b" + item.lower() + r"\b", "label": item})
    return {
        "present": True,
        "employer_blacklist": norm,
        "criteria_md": data.get("criteria_md", "") or "",
        "profile_md": data.get("profile_md", "") or "",
        "error": None,
    }


def main():
    b = load()
    if "--status" in sys.argv:
        if b["present"]:
            print(f"criteria bundle: LOADED ({len(b['employer_blacklist'])} employers, "
                  f"criteria_md {len(b['criteria_md'])} chars, profile_md {len(b['profile_md'])} chars)")
        else:
            print("criteria bundle: MISSING -> " + MISSING_BANNER + f" [{b['error']}]")
        return
    # --emit: hand the prose parts to the workflow (NOT the raw employer regexes).
    # criteria_len/profile_len are UTF-16 code-unit lengths (== JavaScript String.length), so the
    # workflow can verify DETERMINISTICALLY that the relay agent passed the texts through UNCUT —
    # a silently truncated criteria block must trigger the fail-safe, never a weakened check.
    def _len16(s):
        return len((s or "").encode("utf-16-le")) // 2
    out = {"present": b["present"], "criteria_md": b["criteria_md"], "profile_md": b["profile_md"],
           "criteria_len": _len16(b["criteria_md"]), "profile_len": _len16(b["profile_md"]),
           "missingBanner": (None if b["present"] else MISSING_BANNER)}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
