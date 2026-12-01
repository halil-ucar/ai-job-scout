#!/usr/bin/env python3
# Excerpt from the private production repo (as of 2026-07; the Senior rule updated 2026-12) — for illustration only.
"""
prefilter.py — Tier-0 DETERMINISTIC criteria pre-filter (0 tokens, 0 latency).

Runs BEFORE the expensive LLM criteria check ("test ob die Stelle passt"), to drop the
postings that fail an OBJECTIVE, high-confidence rule, so the LLM only sees the survivors.

DESIGN — chosen to NEVER throw out a job that might actually fit (no false negatives):
  - We reject ONLY on confident, word-boundaried signals in the short structured fields
    (job TITLE, employer name):
      * seniority words   (Lead / Principal / Architect(/-ekt) / Expert(e) /
                           Director / Head of / VP / Professional / Staff)
                           A bare "Senior" is NOT rejected here: Senior-titled postings go to the
                           years gate (an extraction agent returns the minimum years the ad requires
                           plus the verbatim quote; code archives only > 3 years backed by the quote;
                           no number, an unreadable ad or an agent failure never rejects).
      * excluded employers — the blacklist is PRIVATE and loaded at runtime from the env
                           bundle (job-scout/criteria_loader.py); NOT hardcoded/committed here.
      * unambiguous non-permanent contract words in the title (Werkstudent / Praktikum /
                           Praktikant / intern(ship) / Ausbildung / Azubi / Minijob /
                           Aushilfe / Volontariat / Freelance / freiberuflich / Honorarbasis /
                           duales Studium / working student)
      * one committed, GENERIC "hard-exclude" criteria guard — the specific terms are OMITTED from
                           this public excerpt (they live in the private production repo). Every other
                           criteria judgement is semantic and deferred entirely to the LLM tiers.
  - We DO **NOT** regex-reject on LOCATION or fit, nor on the criteria — EXCEPT the one committed,
    generic hard-exclude guard (omitted here). Every other criteria judgement (the private excluded
    criteria + the combined-share threshold, rotation exposure) is semantic/ambiguous (e.g. "Berlin"
    in a field but "100% remote") and is deferred ENTIRELY to the LLM tiers. Location leaking into
    Tier 0 is the exact failure mode the project already hit, so it stays out.
  - ASYMMETRY: a hit => confident reject; anything else => return None ("pass up to the LLM").
  - Word boundaries are mandatory so substrings never trigger: Expert!=Expertise,
    Architekt!=Architektur, intern!=internal/international, Praktikum!=Praktikumsbetreuer.
  - FAIL-SAFE: if the private bundle is missing, employer rejects simply do not fire (seniority/
    contract still do) and criteria_present() is False — callers must then flag results, never
    silently pass an excluded employer through. See the workflow's CRITERIA-MISSING handling.

Usage:
  python3 job-scout/prefilter.py infile.json     # annotate; infile = JSON array of {title,company,...}
  cat candidates.json | python3 job-scout/prefilter.py
  python3 job-scout/prefilter.py --selftest      # run the assertion suite (exit 0 = all pass)
Output: the same array with an added "prefilterReject" field (reason string, or null to keep).
"""
import sys, json, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import criteria_loader  # employer blacklist comes from the PRIVATE env bundle, never committed here

# No "Senior" entry on purpose: a Senior title is decided by the years gate, not by Tier 0.
SENIORITY = [
    (re.compile(r"\blead\b", re.I), "title:Lead"),
    (re.compile(r"\bprincipal\b", re.I), "title:Principal"),
    (re.compile(r"\barchite[kc]t\b", re.I), "title:Architect"),          # not Architektur/architecture
    # English bare 'Expert' OR German compound '...experte/-in/-en' (Automationsexperte) — but NOT
    # 'Expertise' and NOT 'Expertenwissen' (trailing-letter lookahead guards the compound form).
    (re.compile(r"\bexpert\b|expert(?:en|innen|in|e)(?![a-z])", re.I), "title:Expert"),
    (re.compile(r"\bdirec?tor\b|\bdirektor\b", re.I), "title:Director"),
    (re.compile(r"\bhead\b", re.I), "title:Head"),                        # 'Head of ...'
    (re.compile(r"\bvp\b|\bvice president\b", re.I), "title:VP"),
    (re.compile(r"\bprofessional\b", re.I), "title:Professional"),
    (re.compile(r"\bstaff\b", re.I), "title:Staff"),
]

# EMPLOYER blacklist is PRIVATE -> loaded at runtime from the env bundle (job-scout/criteria_loader.py),
# never hardcoded here. Each entry's regex must be word-boundaried in the bundle (a 2-letter code \bxy\b must not match inside 'Xyz').
_EMPLOYER_CACHE = None
def _employers():
    """Compile the employer-blacklist regexes from the private bundle. Cached. Empty if bundle missing."""
    global _EMPLOYER_CACHE
    if _EMPLOYER_CACHE is None:
        b = criteria_loader.load()
        rules = []
        for item in b.get("employer_blacklist", []):
            try:
                rules.append((re.compile(item["re"], re.I), "employer:" + item.get("label", "?")))
            except re.error:
                pass
        _EMPLOYER_CACHE = {"present": b["present"], "rules": rules}
    return _EMPLOYER_CACHE

def criteria_present():
    """True if the private criteria bundle was loaded (else employer/criteria cannot be applied)."""
    return _employers()["present"]

CONTRACT = [
    (re.compile(r"\bwerkstudent(?:in|en|innen)?\b|\bwerkstudierende\w*\b|\bworking student\b", re.I), "contract:Werkstudent"),
    (re.compile(r"\bpraktikum\b|\bpraktikant(?:in|en|innen)?\b|\bpraktikumsstelle\b", re.I), "contract:Praktikum"),  # not Praktikumsbetreuer
    (re.compile(r"\bintern\b|\binternship\b", re.I), "contract:Intern"),  # not internal/international
    (re.compile(r"\bausbildung\b|\bauszubildende[rn]?\b|\bazubi\b|\bduales? studium\b", re.I), "contract:Ausbildung"),
    (re.compile(r"\bminijob\b|\baushilfe\b|\bvolont(?:är|ariat|aer|aire)\w*\b", re.I), "contract:Minijob/Aushilfe"),
    (re.compile(r"\bfreelanc\w*\b|\bfreiberuf\w*\b|\bfreie mitarbeit\w*\b|\bhonorarbasis\b|\bauf honorar\b", re.I), "contract:Freelance"),
]

# (The one committed generic criteria guard from the production file is intentionally omitted
# from this public excerpt — the excluded criteria are private; every other criteria call is the LLM's.)

# OFF-ROLE plant/electro automation (user GO 2026-07-06, guards the new role-synonym discovery
# queries against Beifang): dual-use words ("Automatisierung", "Engineer/Techniker") also match
# SPS/plant/electromechanical roles that have nothing to do with AI. Ported from fetch_apis.py's
# proven is_ai() negative filter so it protects ALL sources at Tier 0, not just the API feeds.
# Rule (asymmetric, fires ONLY without any genuine AI signal in the TITLE):
#   (a) a plant/electromechanical marker in the title                  -> reject, or
#   (b) German "automatisierung" + Engineer/Ingenieur/Techniker word   -> reject (SPS/plant role).
# Markers are SUBSTRINGS on purpose — German compounds put the noun last (GesamtANLAGEN,
# SonderMASCHINENbau, GebäudeAUTOMATISIERUNGStechnik); a word-boundary anchor would miss them.
# A bare English "Automation Specialist/Engineer" title carries neither signal -> KEPT.
_AI_SIGNAL = re.compile(
    r"\b("
    r"a\.?i|k\.?i|artificial intelligence|künstliche intelligenz|kuenstliche intelligenz|"
    r"machine learning|ml ?ops|ml|gen ?ai|llm|large language|gpt|prompt\w*|rag|langchain|llama ?index|"
    r"n8n|make\.com|zapier|chatbot\w*|conversational ai|voice ai|applied ai|agentic|ai[- ]?agent\w*|"
    r"ki[- ]?agent\w*|claude|mcp|copilot"
    r")\b", re.I)
_OFFROLE_MARK = re.compile(
    r"(elektroniker|elektrotechnik|elektriker|elektroplan|elektrokonstrukt|"
    r"mechatronik\w*|mechaniker|instandhalt|servicetechnik|monteur|schwei(?:ß|ss)|"
    r"betriebstechnik|anlagen|maschinen|prozessleittechnik|leittechnik|"
    r"automatisierungstechnik|wäge|waege)", re.I)
_SPS = re.compile(r"\bsps\b", re.I)
_GERMAN_AUTO = re.compile(r"automatisierung", re.I)
_ENG_WORD = re.compile(r"\b(engineer\w*|ingenieur\w*|techniker\w*)\b", re.I)


def _offrole_reason(title):
    """Confident off-role plant-automation reject for the TITLE, or None. Never fires when the
    title carries any genuine AI/tool signal (KI/AI/LLM/n8n/... rescues it)."""
    t = title or ""
    if _AI_SIGNAL.search(t):
        return None
    if _OFFROLE_MARK.search(t) or _SPS.search(t):
        return "offrole:plant-electro"
    if _GERMAN_AUTO.search(t) and _ENG_WORD.search(t):
        return "offrole:sps-automatisierung"
    return None


def prefilter_reason(title, company):
    """Return a confident reject reason, or None to pass the posting up to the LLM.
    Employer rejects only fire when the private bundle is loaded; seniority/contract are always on."""
    t = title or ""
    c = company or ""
    for rx, reason in SENIORITY:
        if rx.search(t):
            return reason
    for rx, reason in CONTRACT:
        if rx.search(t):
            return reason
    r = _offrole_reason(t)             # plant/SPS/electro automation without any AI signal (generic, bundle-free)
    if r:
        return r
    for rx, reason in _employers()["rules"]:
        if rx.search(c):
            return reason
    return None


# ----------------------------- self-test -----------------------------
def _selftest():
    # The full assertion suite lives in the PRIVATE production repo. It is intentionally NOT
    # reproduced here: its fixtures are real-world example postings (company names) and this
    # public excerpt shows the ALGORITHM, not the data. prefilter_reason() above is the whole
    # logic — asymmetric, word-boundaried, criteria loaded from the runtime env bundle.
    print("prefilter: selftest fixtures omitted in the public excerpt (algorithm shown above).")
    return 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    raw = open(args[0], encoding="utf-8").read() if args else sys.stdin.read()
    items = json.loads(raw) if raw.strip() else []
    rej = 0
    for it in items:
        reason = prefilter_reason(it.get("title", ""), it.get("company", ""))
        it["prefilterReject"] = reason
        rej += 1 if reason else 0
    print(json.dumps(items, ensure_ascii=False))
    sys.stderr.write(f"prefilter: {len(items)} in, {rej} rejected (regex), {len(items)-rej} -> LLM\n")


if __name__ == "__main__":
    main()
