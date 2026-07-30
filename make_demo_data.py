#!/usr/bin/env python3
"""make_demo_data.py — deterministic generator of SYNTHETIC dashboard data.

The demo dashboard (video replacement, see build_demo.py) must show every status
family and every Prüflisten-/Archiv-section the dashboard renders — but with
100 % INVENTED data. This generator writes demo-seen.json: same schema as the
private ai-job-search-seen.json, but every company is fabricated from word lists
and every URL sits on example.com / example.org / example.net (RFC 2606 reserved
domains). It is committed BECAUSE it is synthetic.

DESIGN
  * Fully deterministic: a fixed SEED drives all jitter; output is byte-identical on
    every run (asserted by --selftest). No wall-clock, no hash-order-dependent output.
    The demo has a FROZEN "today" (DEMO_NOW, baked in by build_demo.py as a Date shim)
    so age-based UI (Zwei Haufen, chronisch, Bewerbungs-Zeitachse) renders like a live
    day — deterministically.
  * Self-contained: it vendors a local norm() kept identical to persist_run.norm so it
    also runs from the PUBLIC showcase repo, where ../job-scout does not exist. When the
    private DB IS present (in the production repo) --selftest additionally proves the demo can
    never leak a real company or a real host.
  * The extra demo-only payload (frozen clock, applog extract, allowlist mirror) lives
    under the top-level "_demo" key; build_demo.py pops it and injects it as the same
    window globals build-artifact.py uses (__APPLOG__, __ALLOWLIST__, __NEVERLIST__).

--selftest asserts:
  (a) zero normalized-company overlap with ../job-scout/ai-job-search-seen.json
      (seen entries AND the demo applog firms, also vs. the real applog extract)
  (b) zero URL-host overlap with the real entries (incl. allowlist/neverlist/verdict hosts)
  (c) two generator runs are byte-identical (determinism)
  (+) structural coverage: all four status families, valid "## Stelle:" dossiers +
      fitScore on matches, and one representative for EVERY Prüflisten-class of the
      Zwei-Haufen display (belegt / botwall / NEIN-Host / ambig / chronisch / notfound /
      allowlist / drift-frei BLOCKED / LIVE / frisch / UNKNOWN<7d), the Archiv specials
      (belowfloor, anonymous, deepcheck with INNOCUOUS reason, Initiativ-Kandidaten),
      and a coherent Bewerbungsstatus extract. NO excluded-criteria reasons anywhere.
When the private DB is absent (public checkout) (a)/(b) print "skipped" and (c)/(+) run.

Usage:
    python3 showcase/make_demo_data.py            # (re)write demo-seen.json
    python3 showcase/make_demo_data.py --selftest # run the assertion suite
"""
import datetime
import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "demo-seen.json")
REAL_DB = os.path.join(HERE, "..", "job-scout", "ai-job-search-seen.json")
REAL_APPLOG = os.path.join(HERE, "..", "job-scout", "applog-status.json")
SEED = 20260707

# Seven fictional runs over a 7-day window (deliberately 2025 dates so they can never be confused
# with a real run id, which are 2026-06/07). Newest sorts last, matching the dashboard's expected sort order.
RUNS = ["2025-10-31", "2025-11-01", "2025-11-02", "2025-11-03", "2025-11-04", "2025-11-05", "2025-11-06"]
# Frozen "today" of the demo (build_demo.py bakes a Date shim so the page renders THIS
# day forever): one day after the newest run — chips like "nächster Lauf prüft" stay true.
DEMO_NOW = "2025-11-07T09:00:00"
TOKENS = {"2025-10-31": 138000, "2025-11-01": 172500, "2025-11-02": 129750, "2025-11-03": 205000,
          "2025-11-04": 151250, "2025-11-05": 224500, "2025-11-06": 149000}
PASSSTATS = {"2025-11-05": [
    {"stage": "api", "added": 121}, {"stage": "p1", "added": 68}, {"stage": "p2", "added": 29},
]}
# Cumulative egress-BLOCKED hosts per run (feeds the Archiv allowlist box + drift logic).
BLOCKED_HOSTS = {
    "2025-11-01": ["talentwall.example.net"],                            # later NEVER-listed
    "2025-11-04": ["ats-partner.example.org", "hr-portal.example.org",
                   "jobs-mirror.example.org"],
    "2025-11-06": ["ats-partner.example.org"],                           # latest engine run
}
# Automatik-Gesundheit of the newest run (Sollwert 0/0 — the demo shows a healthy system).
PRUEFSTATS = {"harvestGap": 0, "staleFresh": 0}

# AGB verdict cache (V10): SAUBER feeds the copy block, NEIN is suppressed/declined.
HOST_VERDICTS = {
    "ats-partner.example.org": {
        "v": "SAUBER", "date": "2025-11-06",
        "note": "AGB geprüft: offizielles Bewerbermanagement-ATS, keine Automatisierungs-"
                "Verbote; Funktions-Probe: konkrete Anzeige lesbar — Freigabe wirkt."},
    "jobs-mirror.example.org": {
        "v": "NEIN", "date": "2025-11-05",
        "note": "AGB untersagen automatisierte Abfragen — nicht aufnehmen."},
}
# Committed egress-allowlist MIRROR of the demo world (window.__ALLOWLIST__).
DEMO_ALLOWLIST = [
    "remotework.example.com", "*.remotework.example.com",
    "jobs-api.example.org", "careers-feed.example.com",
]
# NEVER list of the demo world (window.__NEVERLIST__) — botwall boards, never fetched.
DEMO_NEVERLIST = [
    "talentwall.example.net", "*.talentwall.example.net",
    "jobsuche-aggregator.example.net",
]


def norm(s):
    """Company/title normalization — kept IDENTICAL to persist_run.norm (parity-checked in
    --selftest when the private module is importable), so the overlap assertion uses the very
    same identity the production writer uses."""
    s = (s or "").lower()
    s = re.sub(r"\(?[mwfdx]/[mwfdx]/[mwfdx]\)?", " ", s)
    s = re.sub(r"remote|100%|m/w/d|f/m/d|w/m/d|vollzeit|teilzeit", " ", s)
    s = re.sub(r"[^a-z0-9äöü ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def host_of(url):
    m = re.match(r"^[a-z]+://([^/]+)", url or "", re.I)
    return (m.group(1).lower() if m else "")


# Invented company names (brandable, none real), listed in CONSUMPTION ORDER of the comp()
# iterator below — keep list and add()-sequence in sync. example.com/.org sub-hosts from a slug.
# The last four names are APPLOG-ONLY firms (Bewerbungsstatus rows without a seen[] entry).
COMPANIES = [
    "Nova Semantic", "Verolix Labs", "Cortexa Systems", "Halcyon Data", "Lumen Dialogue",
    "Fenwick AI", "Orbita Automations", "Zephyra Analytics", "Quantid Robotics", "Aurelio Vision",
    "Nimbus Cortex", "Vantiq Flows", "Sylphware", "Kaleido NLP", "Terravox", "Mirador AI",
    "Bellstrom Automata", "Palewind Systems", "Cindershift", "Novexa", "Brightloom", "Cardyn Labs",
    "Elowen Tech", "Fjordly", "Greuze AI", "Halyard Digital", "Ixora Systems", "Jansenware",
    "Kestrel Flows", "Lyrata AI", "Mossbyte", "Nyxel", "Obsidiq", "Perigon AI", "Quillby",
    "Ravenna Systems", "Solvex Labs", "Tindrel", "Ulmara Systems", "Veyra Dynamics",
    "Windmere Cortex", "Crestervine", "Duskforge Analytics", "Opaline Works",
]

# ---- FILLER pool (fuller demo): extra invented companies used ONLY for BULK filler postings so
# the demo looks like a live multi-run search instead of a near-empty one. Kept SEPARATE from
# COMPANIES (never drawn via comp(), so the applog-referenced trailing names stay intact). Names
# are clearly brandable/fictional; --selftest proves zero overlap with the real DB.
_FILLER_STEMS = [
    "Zephlox", "Marnovo", "Kelvara", "Tovelin", "Braximo", "Quenvor", "Sarnexis", "Voltreau",
    "Ondavia", "Yrixis", "Pembero", "Crelith", "Wovance", "Trilune", "Norvexa", "Baxenfeld",
    "Delarq", "Fivora", "Greltis", "Hovanet", "Iskaria", "Jorlune", "Kravix", "Loxbury",
    "Meranthe", "Nybris", "Palverio", "Quorvex", "Rendalia", "Solvexo", "Tarnwick", "Umbravent",
    "Vexoria", "Wandrel", "Xelora", "Yttova", "Zorbec", "Avantel", "Blixard", "Cendris",
    "Doviqua", "Elyvane", "Fondris", "Gravonix", "Helvory", "Indravo", "Jexbourne", "Kynareth",
    "Lumavox", "Ostreon",
]
_FILLER_TAILS = ["Labs", "AI", "Systems", "Digital", "Dynamics", "Works", "Cortex",
                 "Automations", "Analytics", "Flows", "Technologies", "Software"]


def _filler_companies(n):
    """Deterministic list of n unique invented 'Stem Tail' names, none already in COMPANIES."""
    taken, out, i = set(COMPANIES), [], 0
    while len(out) < n:
        name = "%s %s" % (_FILLER_STEMS[i % len(_FILLER_STEMS)],
                          _FILLER_TAILS[i % len(_FILLER_TAILS)])
        i += 1
        if name not in taken:
            taken.add(name)
            out.append(name)
    return out


# In-scope job titles for the filler bulk (AI/automation IC roles matching the demo profile).
_F_TITLES = [
    "AI Engineer (m/w/d)", "Junior AI Engineer (m/w/d)", "AI Consultant (Junior)",
    "GenAI Engineer (Remote)", "LLM Engineer (m/w/d)", "AI Automation Engineer",
    "Prompt Engineer (m/w/d)", "Machine Learning Engineer (LLM)", "AI Developer (m/w/d)",
    "KI-Entwickler (m/w/d)", "AI Solutions Engineer", "NLP Engineer (m/w/d)",
    "AI Automation Specialist (m/w/d)", "KI-Berater (m/w/d)", "Applied AI Engineer",
    "AI Platform Engineer", "KI-Ingenieur Automatisierung (m/w/d)", "Conversational AI Engineer",
    "RAG Engineer (m/w/d)", "AI Integration Engineer (m/w/d)",
]
_F_REMOTE = ["Remote (DE)", "Remote (DE/AT)", "Remote (EU/DE)", "100 % Remote (Deutschland)"]
_F_NEAR = ["Leipzig (hybrid)", "Halle (Saale) / hybrid", "Remote (DE), Termine Leipzig"]
_F_FAR = ["München (On-site)", "Berlin (4 Tage Präsenz)", "Frankfurt (hybrid)",
          "Hamburg (On-site)", "Stuttgart (Präsenz)"]


def _kdoss(title, extra):
    """A short Sonnet-Kurzcheck dossier for a filler Prüflisten entry (unverified). Synthetic."""
    return ("Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
            "- Rolle passt zum Profil (%s)\n- %s" % (title, extra))


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _dossier(title, company, fit, remote_line, criteria_line, extra=None, verdikt=None):
    """A plausible German Opus-style dossier ('## Stelle:' + Verdikt + facts). Synthetic."""
    if verdikt is None:
        verdikt = "BEWERBEN" if fit >= 55 else "PRÜFLISTE"
    lines = [
        "## Stelle: %s — %s (DEMO, fiktiv)" % (title, company),
        "",
        "**Verdikt: %s (Fit %d/100).** %s" % (verdikt, fit, remote_line),
        "",
        "- Rolle deckt sich mit dem Profil (Python, LLM-Orchestrierung, Prompt Engineering) — 7/8 Must-haves",
        "- %s" % criteria_line,
        "- Vertrag: unbefristete Festanstellung laut Anzeige",
    ]
    if extra:
        lines.append("- %s" % extra)
    return "\n".join(lines)


def build_db():
    """Return the synthetic DB dict. Pure + deterministic (only the seeded RNG varies values)."""
    rng = random.Random(SEED)
    ci = iter(range(len(COMPANIES)))

    def comp():
        return COMPANIES[next(ci)]

    def url(c, path):
        # both TLDs are RFC 2606 reserved; parity of the slug length picks one deterministically
        # (no hash() — hash randomization would break byte-identical determinism across runs)
        tld = "com" if (len(slug(c)) % 2 == 0) else "org"
        return "https://careers.%s.example.%s/%s" % (slug(c), tld, path)

    seen = []

    def add(company, title, status, run, **kw):
        e = {"url": kw.pop("url", None) or url(company, slug(title)),
             "company": company, "title": title, "status": status,
             "firstSeen": kw.pop("firstSeen", run), "lastChanged": run}
        e.update(kw)
        seen.append(e)
        return e

    # ---- MATCHES (included*, full German dossier, fitScore 55-85) --------------------------
    c = comp()  # Nova Semantic — an ACTIVE match, with repost history + applied + letterRequested
    add(c, "Junior AI Engineer (m/w/d)", "included", RUNS[3], firstSeen=RUNS[1],
        fitScore=82, dateConfirmed=True, date="2025-10-30", location="Remote (DE)",
        locationConfirmed=True, livenessConfirmed=True,
        scoredBy="opus-deepcheck",
        criteriaConfirmed=True, criteriaEvidence="Website geprüft: internes KI-Produktteam, alle Ausschluss-Kriterien unter der Schwelle (Fakt).",
        supersededUrls=["https://careers.%s.example.com/junior-ai-engineer-old" % slug(c)],
        applied="2025-11-06", letterRequested="2025-11-06",
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier=_dossier("Junior AI Engineer", c, 82,
                         "Voll-Remote in Deutschland, unbefristet.",
                         "Kriterien: geprüft, unkritisch — Conversational-AI-Produkt (Fakt, Website geprüft).",
                         "Repost erkannt: Anzeige unter neuer Job-ID wieder live, alte URL in der Historie."),
        note="Voll-Remote DE. Bereits beworben, Anschreiben angefordert.")

    c = comp()  # Verolix Labs — ≤50 km (Leipzig) hybrid match
    add(c, "AI Consultant (Junior)", "included", RUNS[2], firstSeen=RUNS[2],
        fitScore=74, dateConfirmed=True, date="2025-10-28", location="Leipzig (hybrid)",
        locationConfirmed=True, livenessConfirmed=True,
        scoredBy="opus-deepcheck", criteriaConfirmed=True,
        criteriaEvidence="Referenzen breit gestreut, Ausschluss-Kriterien unter der Schwelle (Schätzung).",
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier=_dossier("AI Consultant (Junior)", c, 74,
                         "Hybrid Leipzig, 2 Tage/Woche vor Ort — innerhalb des 50-km-Radius.",
                         "Kriterien: Multi-Kunden-Beratung ohne Rotationszwang, Ausschluss-Kriterien unter der Schwelle (Schätzung)."),
        note="Leipzig-HQ, hybrid — 50-km-Kriterium erfüllt. Unbefristet.")

    c = comp()  # Cortexa Systems — remote match, workflow automation
    add(c, "AI Automation Engineer", "included", RUNS[2], firstSeen=RUNS[2],
        fitScore=66, dateConfirmed=False, date="", location="Remote (EU/DE)",
        locationConfirmed=True, livenessConfirmed=True,
        scoredBy="opus-deepcheck", criteriaConfirmed=True,
        criteriaEvidence="SaaS-Anbieter für Workflow-Automation, keine Ausschluss-Kriterien im Fokus (Fakt).",
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier=_dossier("AI Automation Engineer", c, 66,
                         "Remote-first inkl. Deutschland, unbefristet.",
                         "Kriterien: Open-Source-Automation (n8n/Make-Klasse), unkritisch (Fakt).",
                         "Anzeigedatum nicht kanonisch bestätigt — Liveness hart geprüft (HTTP 200)."),
        note="Remote-DE, Workflow-Automation, unbefristet. Datum unbestätigt, aber live.")

    c = comp()  # Halcyon Data — included-caution (multi-Kunden, Kriterien-Grenzfall)
    add(c, "KI-Entwickler (w/m/d)", "included-caution", RUNS[3], firstSeen=RUNS[3],
        fitScore=58, dateConfirmed=True, date="2025-11-01", location="Remote (DE), Termine Halle (Saale)",
        locationConfirmed=True, livenessConfirmed=True,
        scoredBy="opus-deepcheck", criteriaConfirmed=True,
        criteriaEvidence="Multi-Kunden-Softwarehaus; ein Ausschluss-Kriterium knapp unter der Schwelle vorhanden (Schätzung).",
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier=_dossier("KI-Entwickler", c, 58,
                         "Remote-DE mit gelegentlichen Terminen in Halle (Saale) — im 50-km-Radius.",
                         "Kriterien: Vorsicht — ein Ausschluss-Kriterium knapp unter der Schwelle — Grenzfall.",
                         "CAUTION: Kriterien-Grenzfall manuell gegenprüfen, bevor beworben wird."),
        note="Grenzfall: ein Ausschluss-Kriterium knapp unter der Schwelle. Vor Bewerbung manuell prüfen.")

    # ---- UNVERIFIED (open Prüfliste) — one representative per Zwei-Haufen-Klasse ------------
    # HAUFEN 1 "Manuell prüfen — du bist dran":
    c = comp()  # Lumen Dialogue — BELEGT: voller Opus-Check, aber unter der Match-Schwelle 50
    add(c, "AI Engineer (Generative)", "unverified-needs-manual-check", RUNS[3], firstSeen=RUNS[2],
        fitScore=46, kurzFitScore=58, dateConfirmed=True, date="2025-10-26", location="Remote (DE)",
        scoredBy="opus-deepcheck", livenessConfirmed=True, locationConfirmed=True,
        criteriaConfirmed=True, criteriaEvidence="Produktfirma Conversational Search, unkritisch (Fakt).",
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier=_dossier("AI Engineer (Generative)", c, 46,
                         "Remote-DE, unbefristet — aber Schwerpunkt Backend-Plattform, KI-Anteil ~30 %.",
                         "Kriterien: geprüft, unkritisch (Fakt).",
                         "Fit unter der Match-Schwelle 50 — Grenzfall, deine Entscheidung.",
                         verdikt="PRÜFLISTE"),
        note="Voll geprüft: Rolle nur teilweise KI — unter Match-Schwelle 50, Grenzfall für dich.")

    c = comp()  # Fenwick AI — BELEGT: Opus-Check fertig, aber Standort-Gate offen
    add(c, "AI Engineer — NLP", "unverified-needs-manual-check", RUNS[2], firstSeen=RUNS[2],
        fitScore=63, dateConfirmed=True, date="2025-10-22", location="hybrid (Stadt unklar)",
        scoredBy="opus-deepcheck", livenessConfirmed=True, locationConfirmed=False,
        criteriaConfirmed=True, criteriaEvidence="Produktfirma NLP/Suche, unkritisch (Fakt).",
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier=_dossier("AI Engineer — NLP", c, 63,
                         "Standort unklar: \"hybrid\" genannt, aber ohne Stadt — Radius nicht bestätigbar.",
                         "Kriterien: geprüft, unkritisch (Fakt).",
                         "Standort NICHT positiv bestätigt → bleibt unverifiziert, kein Treffer."),
        note="Fachlich Top, aber Standort nicht positiv bestätigbar (\"hybrid\" ohne Stadt). Manuell klären.")

    c = comp()  # Orbita Automations — CRITERIA-MISSING + eigene Bot-Abwehr (AMBIG) → SELBST NACHSEHEN
    add(c, "AI Automation Specialist", "unverified-CRITERIA-MISSING", RUNS[1], firstSeen=RUNS[1],
        fitScore=62, dateConfirmed=False, date="", location="Remote (DE)",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="AMBIG", sweepChecked="2025-11-06",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt zum Profil (Automation Specialist, n8n/Make)\n"
                "- Privater Kriterien-Bundle fehlte in diesem Lauf — Arbeitgeber/Kriterien NICHT geprüft",
        note="Privater Kriterien-Bundle war in diesem Lauf nicht geladen — Arbeitgeber/Kriterien NICHT geprüft. "
             "Rollen-Fit grob geschätzt, aber nicht als Treffer behandeln.")

    c = comp()  # Zephyra Analytics — BOTWALL: Fund liegt auf einem NEVER-Host (nie fetchen)
    add(c, "GenAI Engineer (Remote)", "unverified-needs-manual-check", RUNS[3], firstSeen=RUNS[3],
        fitScore=71, dateConfirmed=False, date="", location="Remote (DE)",
        url="https://talentwall.example.net/job/98213-genai-engineer",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="AMBIG", sweepChecked="2025-11-04",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt zum Profil (GenAI Engineer)\n"
                "- Nur über Botwall-Board sichtbar — kanonische Arbeitgeber-Anzeige nicht gefunden\n"
                "- Standortsignal: \"Remote (Germany)\" laut Listing",
        note="Nur über Botwall-Board sichtbar; kanonischer ATS-Link fehlt. Anzeige selbst nachsehen (🔍-Weg).")

    c = comp()  # Quantid Robotics — Host vom Nutzer ABGELEHNT (AGB-Verdikt NEIN)
    add(c, "Junior LLM Engineer", "unverified-needs-manual-check", RUNS[2], firstSeen=RUNS[2],
        fitScore=66, dateConfirmed=False, date="", location="Remote (DE/AT)",
        url="https://jobs-mirror.example.org/listing/4471-junior-llm-engineer",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="BLOCKED", sweepChecked="2025-11-05",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (LLM Engineer, Junior-Level explizit)\n"
                "- Host laut AGB-Prüfung nicht automatisiert abfragbar (Verdikt NEIN)",
        note="Job-Spiegel-Portal; AGB-Verdikt NEIN — nur manuell nachsehbar.")

    c = comp()  # Aurelio Vision — AMBIG: eigene Bot-Abwehr, strukturell nicht bestätigbar
    add(c, "Applied AI Engineer", "unverified-needs-manual-check", RUNS[1], firstSeen=RUNS[0],
        fitScore=68, dateConfirmed=True, date="2025-10-18", location="Köln / Remote",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="AMBIG", sweepPrev="UNKNOWN", sweepChecked="2025-11-06",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (Applied AI, LangChain/RAG im Text)\n"
                "- Karriereseite mit eigener Bot-Abwehr — Live-Status nicht automatisch bestätigbar",
        note="Eigene Bot-Abwehr auf der Karriereseite — nicht automatisch prüfbar. Manuell nachsehen.")

    c = comp()  # Nimbus Cortex — CHRONISCH: Seite seit >7 Tagen gestört (UNKNOWN)
    add(c, "AI Consultant — Verwaltung", "unverified-needs-manual-check", RUNS[1], firstSeen=RUNS[0],
        fitScore=61, dateConfirmed=True, date="2025-10-14", location="Remote (DE)",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="UNKNOWN", sweepChecked="2025-10-27",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (KI-Beratung öffentliche Hand, Umsetzungsfokus)\n"
                "- Portal antwortet seit Tagen mit Timeout — Live-Status offen",
        note="Portal-Timeout seit Tagen (Redirect-Schleife) — chronisch, manuell nachsehen.")

    c = comp()  # Vantiq Flows — NOTFOUND: Karriereseite LIVE, konkrete Anzeige nicht auffindbar
    add(c, "AI Workflow Engineer", "unverified-needs-manual-check", RUNS[1], firstSeen=RUNS[0],
        fitScore=72, dateConfirmed=False, date="", location="Remote (DE)",
        url="https://careers.vantiq-flows.example.org/jobs",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        upgradeChecked="2025-11-06",
        sweepStatus="LIVE", sweepChecked="2025-10-29",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (Workflow-Automation mit LLM-Agenten)\n"
                "- Fund zeigt nur auf die Karriere-Übersicht; die konkrete Anzeige war in 7 Tagen Ernte nicht kanonisierbar",
        note="Karriereseite erreichbar, aber die konkrete Anzeige ist nicht auffindbar — Ernte erschöpft, selbst nachsehen.")

    c = comp()  # Sylphware — ALLOWLIST: Egress-Sperre, Host AGB-geprüft SAUBER -> Copy-Block
    add(c, "KI-Spezialist Automatisierung (m/w/d)", "unverified-needs-manual-check", RUNS[2], firstSeen=RUNS[2],
        fitScore=69, dateConfirmed=False, date="", location="Remote (DE)",
        url="https://ats-partner.example.org/jobs/7719-ki-spezialist-automatisierung",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="BLOCKED", sweepChecked="2025-11-06",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (KI-Spezialist, Automatisierung, n8n erwähnt)\n"
                "- Host von der Egress-Sperre blockiert — AGB-geprüft SAUBER, wartet auf deine Freigabe",
        note="Egress-blockierter ATS-Host, AGB-geprüft SAUBER — Freigabe-Zeilen direkt an der Karte.")

    # HAUFEN 2 "Wird automatisch geprüft — nichts zu tun":
    c = comp()  # Kaleido NLP — BELEGT: voller Opus-Check, aber unter der Match-Schwelle 50 → ENTSCHEIDEN
    add(c, "Junior ML / AI Engineer", "unverified-needs-manual-check", RUNS[2], firstSeen=RUNS[1],
        fitScore=47, dateConfirmed=True, date="2025-10-25", location="Remote (DE)",
        url="https://remotework.example.com/positions/9210-junior-ml-ai-engineer",
        scoredBy="opus-deepcheck", livenessConfirmed=True, locationConfirmed=True,
        criteriaConfirmed=True, criteriaEvidence="Produktfirma ML-Tooling, unkritisch (Fakt).",
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier=_dossier("Junior ML / AI Engineer", c, 47,
                         "Remote-DE, unbefristet — Rolle aber eher klassisches ML als LLM/Agenten.",
                         "Kriterien: geprüft, unkritisch (Fakt).",
                         "Fit unter der Match-Schwelle 50 — Grenzfall, deine Entscheidung.", verdikt="PRÜFLISTE"),
        note="Voll geprüft: eher klassisches ML als LLM/Agenten — unter Match-Schwelle 50, Grenzfall für dich.")

    c = comp()  # Terravox — LIVE an konkreter Anzeige: die Ernte des nächsten Laufs
    add(c, "AI Engineer — Platform", "unverified-needs-manual-check", RUNS[1], firstSeen=RUNS[1],
        fitScore=67, dateConfirmed=True, date="2025-10-20", location="Remote (DE)",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="LIVE", sweepChecked="2025-11-06",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (Plattform-Rolle mit LLM-Integrationen)\n"
                "- Anzeige live an konkreter URL — nächster Lauf macht den vollen Opus-Check",
        note="Sweep: Anzeige LIVE an konkreter URL — der nächste Lauf zieht sie in den Opus-Check.")

    c = comp()  # Mirador AI — FRISCH (neuester Lauf, noch kein Sweep-Stempel) + 🔍 angefordert
    add(c, "Prompt Engineer (m/w/d)", "unverified-needs-manual-check", RUNS[3], firstSeen=RUNS[3],
        fitScore=60, dateConfirmed=False, date="", location="Remote (DE)",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        deepcheckRequested="2025-11-06",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (Prompt Engineering, RAG-Aufbau)\n"
                "- Frischer Fund aus dem neuesten Lauf — Anzeigentext per 🔍 übermittelt",
        note="Frisch aus dem neuesten Lauf; Anzeigentext per 🔍 übermittelt — voller Opus-Check im nächsten Lauf.")

    c = comp()  # Bellstrom Automata — UNKNOWN, aber jung (<7 Tage): tägliche Neuprüfung
    add(c, "KI-Integrationsentwickler (m/w/d)", "unverified-needs-manual-check", RUNS[3], firstSeen=RUNS[2],
        fitScore=63, dateConfirmed=True, date="2025-10-30", location="Remote (DE)",
        scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
        sweepStatus="UNKNOWN", sweepPrev="LIVE", sweepChecked="2025-11-05",
        dossier="Kurzcheck (unverifiziert, Bewertung von Sonnet):\n"
                "- Rolle passt (KI-Integration, API-Anbindung von LLMs)\n"
                "- Karriereseite aktuell gestört (TLS-Fehler) — Sweep prüft täglich neu",
        note="Seite aktuell gestört (TLS-Fehler) — Automatik prüft täglich neu.")

    # ---- CLOSED (incl. closed-user-* and swept closed-dead/soft-dead with sweptFrom) --------
    c = comp()  # Palewind Systems — swept dead EX-TREFFER (Initiativ-Kandidat #1, Fit 82)
    add(c, "AI Engineer", "closed-dead", RUNS[3], firstSeen=RUNS[0], sweptFrom="included",
        fitScore=82, dateConfirmed=True, date="2025-10-10", location="Remote (DE)",
        scoredBy="opus-deepcheck",
        dossier=_dossier("AI Engineer", c, 82,
                         "Voll-Remote in Deutschland, unbefristet.",
                         "Kriterien: Produktfirma Robotik-Software, unkritisch (Fakt)."),
        note="Sweep: Live-Check HTTP 410 Gone — vormaliger Treffer, Anzeige nach 3 Tagen entfernt.")
    c = comp()  # Cindershift — swept soft-dead EX-TREFFER (Initiativ-Kandidat #2, Fit 77)
    add(c, "GenAI Solutions Engineer", "closed-soft-dead", RUNS[2], firstSeen=RUNS[1], sweptFrom="included",
        fitScore=77, dateConfirmed=True, date="2025-10-24", location="Remote (DE)",
        scoredBy="opus-deepcheck",
        dossier=_dossier("GenAI Solutions Engineer", c, 77,
                         "Remote-DE, unbefristet.",
                         "Kriterien: Agentur für GenAI-Integrationen, unkritisch (Fakt)."),
        note="Sweep: leitet auf 'Position besetzt' um — vormaliger Treffer, schnell vergeben.")
    c = comp()  # Novexa — swept soft-dead unverified
    add(c, "AI Automation Manager", "closed-soft-dead", RUNS[3], firstSeen=RUNS[1], sweptFrom="unverified",
        fitScore=61, note="Sweep: leitet auf 'Position filled' um.")
    c = comp()  # Brightloom — user checked
    add(c, "KI Berater (m/w/d)", "closed-user-checked", RUNS[2], firstSeen=RUNS[1],
        fitScore=57, userAction="checked", note="[Du, %s] passt nicht, andere Ausrichtung." % RUNS[2])
    c = comp()  # Cardyn Labs — user dismissed (Verworfen-Ansicht)
    add(c, "AI Engineer — Data Platform", "closed-user-dismissed", RUNS[2], firstSeen=RUNS[1],
        fitScore=55, userAction="dismissed", note="[Du, %s] verworfen." % RUNS[2])
    c = comp()  # Elowen Tech — user applied (unverified that got applied)
    add(c, "AI Automation Engineer (Entry)", "closed-user-applied", RUNS[2], firstSeen=RUNS[0],
        fitScore=64, userAction="applied", applied="2025-11-05", note="[Du, %s] beworben." % RUNS[2])
    c = comp()  # Fjordly — plain dead
    add(c, "AI Consultant", "closed-dead", RUNS[1], firstSeen=RUNS[0],
        note="Sweep: HTTP 404 — Anzeige offline.")

    # ---- EXCLUDED (innocuous reasons only: seniority/location/contract/role/employer/dublette/
    #      fit-floor/anonym/deepcheck-Vertragsart|Standort; NO excluded-criteria reasons ANYWHERE) --
    c = comp()
    add(c, "AI Engineering Expert (m/w/d)", "excluded-title:Expert", RUNS[3], firstSeen=RUNS[3],
        note="Tier-0: Titel enthält Expert — über der Ziel-Seniorität.")
    c = comp()
    add(c, "AI Sales Development Representative", "excluded-t1-role:not-ai", RUNS[3], firstSeen=RUNS[3],
        note="Tier-1: Rolle primär Vertrieb, keine AI-IC-Rolle.")
    c = comp()
    add(c, "AI Engineer — relocation EU", "excluded-t1-employer:anonymous", RUNS[2], firstSeen=RUNS[2],
        note="Tier-1: anonymer Vermittler/Relocation-Intermediär, kein echter Arbeitgeber.")
    c = comp()
    add(c, "AI Product Marketing Manager", "excluded-role-offrole", RUNS[2], firstSeen=RUNS[2],
        note="Tier-1: Rolle primär Marketing/Produkt, keine AI-Engineering-Rolle.")
    c = comp()
    add(c, "Senior AI Solution Architect", "excluded-title:Senior", RUNS[1], firstSeen=RUNS[1],
        note="Tier-0: Titel enthält Senior/Architect — über der Ziel-Seniorität.")
    c = comp()
    add(c, "AI Engineer (On-site München)", "excluded-location-Munich", RUNS[1], firstSeen=RUNS[1],
        note="5 Tage/Woche vor Ort in München (>50 km), keine Remote-Option.")
    c = comp()
    add(c, "Werkstudent KI & Automatisierung (m/w/d)", "excluded-contract:Werkstudent", RUNS[1], firstSeen=RUNS[1],
        note="Tier-0: Werkstudentenstelle — keine unbefristete Festanstellung.")
    c = comp()
    add(c, "AI Automation Freelancer (m/w/d)", "excluded-contract:Freelance", RUNS[0], firstSeen=RUNS[0],
        note="Tier-0: Freelance/Honorarbasis — keine unbefristete Festanstellung.")
    c = comp()
    add(c, "AI Engineer (Frankfurt, hybrid)", "excluded-location-Frankfurt", RUNS[0], firstSeen=RUNS[0],
        note="Standort Frankfurt mit Präsenzpflicht (>50 km), keine Voll-Remote-Option.")
    c = comp()
    add(c, "AI Engineer (m/w/d)", "excluded-employer", RUNS[0], firstSeen=RUNS[0],
        note="Tier-0: Arbeitgeber steht auf der privaten Ausschlussliste (im Bundle, nicht öffentlich).")
    c = comp()
    add(c, "KI-Trainer / Dozent (m/w/d)", "excluded-role-training", RUNS[0], firstSeen=RUNS[0],
        note="Rolle ist Bildungsanbieter/Dozent, keine AI-Engineering-Rolle.")
    c = comp()
    add(c, "Lead AI Engineer", "excluded-title:Lead", RUNS[0], firstSeen=RUNS[0],
        note="Tier-0: Titel enthält Lead — über der Ziel-Seniorität.")
    c = comp()  # a duplicate that folded (canonical repost-dedup demo)
    add(c, "AI Automation Specialist (m/w/d)", "excluded-duplicate", RUNS[0], firstSeen=RUNS[0],
        note="Repost der gleichen Anzeige unter neuer Board-ID — als Dublette gefaltet.")
    c = comp()  # Tiefencheck-Reject mit UNVERFÄNGLICHEM Grund (Vertragsart) — Archiv "Aussortiert"
    add(c, "AI Developer (m/w/d)", "excluded-deepcheck", RUNS[3], firstSeen=RUNS[3],
        fitScore=58, dateConfirmed=True, date="2025-10-29", location="Remote (DE)",
        scoredBy="opus-deepcheck",
        dossier=_dossier("AI Developer", c, 58,
                         "Remote-DE — aber Vertrag laut Anzeige auf 24 Monate befristet.",
                         "Kriterien: geprüft, unkritisch (Fakt).",
                         "Vertrag: befristet (24 Monate) — keine unbefristete Festanstellung.",
                         verdikt="ABLEHNEN"),
        note="Tiefencheck: Vertrag befristet (24 Monate) — keine unbefristete Festanstellung.")
    c = comp()  # Tiefencheck-Reject #2 (Standort) — Archiv "Aussortiert"
    add(c, "Machine Learning Engineer (LLM)", "excluded-deepcheck", RUNS[2], firstSeen=RUNS[2],
        fitScore=61, dateConfirmed=True, date="2025-10-21", location="Berlin (4 Tage Präsenz)",
        scoredBy="opus-deepcheck",
        dossier=_dossier("Machine Learning Engineer (LLM)", c, 61,
                         "Berlin mit Präsenzpflicht 4 Tage/Woche — weit außerhalb des 50-km-Radius, keine Remote-Option.",
                         "Kriterien: geprüft, unkritisch (Fakt).",
                         "Standort: Präsenzpflicht Berlin — Ausschluss nach Radius-Kriterium.",
                         verdikt="ABLEHNEN"),
        note="Tiefencheck: Präsenzpflicht 4 Tage/Woche in Berlin (>50 km), keine Remote-Option.")
    c = comp()  # Opus-bewertet unter Fit 40 — eigene Archiv-Sektion "Unter Fit-40 (Opus-bewertet)"
    add(c, "AI Support Specialist", "excluded-belowfloor", RUNS[3], firstSeen=RUNS[3],
        fitScore=32, dateConfirmed=True, date="2025-11-02", location="Remote (DE)",
        scoredBy="opus-deepcheck", kurzFitScore=44,
        dossier=_dossier("AI Support Specialist", c, 32,
                         "Remote-DE, unbefristet — aber Rolle ist 1st-Level-Support mit KI-Tools, kein Engineering.",
                         "Kriterien: geprüft, unkritisch (Fakt).",
                         "Fit 32 — unter der Archivgrenze 40 (Opus-bewertet).",
                         verdikt="ABLEHNEN"),
        note="Voll geprüft: Support-Rolle mit KI-Tool-Nutzung, kein Engineering — Fit 32, unter der Archivgrenze.")
    # Anonymes Posting (Arbeitgeber nie prüfbar) — Badge "Anonym" im Archiv. Firmenfeld ist
    # bewusst ein Anonymitätswort (whole-field + Klammerzusatz, wie die persist-Regel matcht).
    add("Unbekannt (Vermittler)", "KI-Entwickler für internes Projekt (m/w/d)", "excluded-anonymous",
        RUNS[2], firstSeen=RUNS[2],
        url="https://jobsuche-aggregator.example.net/anzeige/55812",
        fitScore=57, dateConfirmed=False, date="",
        scoredBy="opus-deepcheck",
        dossier="## Stelle: KI-Entwickler für internes Projekt — Arbeitgeber anonym (DEMO, fiktiv)\n\n"
                "**Verdikt: ABLEHNEN (Fit 57/100).** Anzeige ohne Arbeitgebernennung.\n\n"
                "- Rolle passt fachlich (KI-Entwicklung, LLM-Integration)\n"
                "- Arbeitgeber anonym (\"Unbekannt (Vermittler)\") — Kriterien NIE prüfbar\n"
                "- Anonymitäts-Regel: kein Arbeitgeber, kein Treffer",
        note="Anonymes Posting über Vermittler — Arbeitgeber/Kriterien nie prüfbar, automatisch aussortiert.")

    # ---- FILLER postings (deterministic BULK so the demo looks like a live multi-run search) --
    # The hand-crafted entries above cover every DISPLAY class; these add realistic funnel bulk
    # (most postings excluded, then Prüfliste, then closed, few matches). Companies come from a
    # SEPARATE invented pool (never comp(), so the applog-referenced trailing names stay intact).
    # Every count below is recomputed from these entries → all aggregates reconcile (--selftest).
    _fill = _filler_companies(258)
    _fi = iter(_fill)

    def fc():
        return next(_fi)

    def two_runs():
        """(firstSeen, lastChanged), lastChanged >= firstSeen, biased LATER — for fresh open items."""
        a = rng.randrange(0, 4)
        return RUNS[a], RUNS[rng.randrange(a, 4)]

    def even_runs():
        """(firstSeen, lastChanged) with lastChanged spread EVENLY over the runs — for the archived
        BULK (a filtered posting's lastChanged is just the run that found it), so the per-run feed
        stays balanced instead of piling the whole funnel onto the newest run."""
        b = rng.randrange(0, 4)
        return RUNS[rng.randrange(0, b + 1)], RUNS[b]

    # 15 extra MATCHES (full Opus dossier, fitScore 56-84, criteria positively cleared). Three more
    # than the funnel needs: 3 Treffer get a "Vorgemerkt" mark below (which hides them from Start),
    # so the extra 3 keep the visible Treffer count stable while the Bewerbungen badge shows 3.
    for _ in range(15):
        fs, lc = two_runs()
        title = rng.choice(_F_TITLES)
        fit = rng.randint(56, 84)
        near = rng.random() < 0.35
        loc = rng.choice(_F_NEAR) if near else rng.choice(_F_REMOTE)
        fakt = "Fakt" if rng.random() < 0.5 else "Schätzung"
        company = fc()
        add(company, title, "included", lc, firstSeen=fs,
            fitScore=fit, dateConfirmed=True, date="2025-10-%02d" % rng.randint(10, 28),
            location=loc, locationConfirmed=True, livenessConfirmed=True,
            scoredBy="opus-deepcheck", criteriaConfirmed=True,
            criteriaEvidence="Arbeitgeber geprüft: Produkt-/SaaS-Fokus, Ausschluss-Kriterien unter der Schwelle (%s)." % fakt,
            sweepStatus="LIVE", sweepChecked=RUNS[-1],
            dossier=_dossier(title, company, fit,
                             "Hybrid im 50-km-Radius, unbefristet." if near else "Voll-Remote in Deutschland, unbefristet.",
                             "Kriterien: geprüft, unkritisch (%s)." % fakt),
            note="%s — %s. Unbefristet." % (loc, "50-km-Kriterium erfüllt" if near else "Voll-Remote DE"))

    # 27 extra UNVERIFIED — ALL manuell, so the Automatik pile stays tiny.
    # Split: ~1/5 belegt (ENTSCHEIDEN, Opus unter Fit-50), 1/5 botwall + 3/5 ambig (SELBST NACHSEHEN).
    # NONE are LIVE-harvest / frisch / UNKNOWN-young, so none land in the AUTOMATISCH pile.
    _NEVER_HOSTS = ["talentwall.example.net", "jobsuche-aggregator.example.net"]
    for k in range(27):
        fs, lc = two_runs()
        title = rng.choice(_F_TITLES)
        company = fc()
        bucket = "belegt" if k % 5 == 0 else ("botwall" if k % 5 == 1 else "ambig")
        if bucket == "belegt":  # Opus-Urteil, aber unter der Match-Schwelle 50 → ENTSCHEIDEN
            fit = rng.randint(42, 49)
            add(company, title, "unverified-needs-manual-check", lc, firstSeen=fs,
                fitScore=fit, location=rng.choice(_F_REMOTE),
                dateConfirmed=True, date="2025-10-%02d" % rng.randint(12, 30),
                scoredBy="opus-deepcheck", livenessConfirmed=True, locationConfirmed=True,
                criteriaConfirmed=True, criteriaEvidence="Arbeitgeber geprüft, unkritisch (Fakt).",
                sweepStatus="LIVE", sweepChecked=RUNS[-1],
                dossier=_dossier(title, company, fit,
                                 "Remote-DE, unbefristet — KI-Anteil der Rolle aber nur ~%d %%." % rng.randint(30, 45),
                                 "Kriterien: geprüft, unkritisch (Fakt).",
                                 "Fit unter der Match-Schwelle 50 — Grenzfall, deine Entscheidung.", verdikt="PRÜFLISTE"),
                note="Voll geprüft: unter der Match-Schwelle 50 — Grenzfall für dich.")
        elif bucket == "botwall":  # Fund nur auf einem NEVER-Board → SELBST NACHSEHEN
            host = _NEVER_HOSTS[k % len(_NEVER_HOSTS)]
            add(company, title, "unverified-needs-manual-check", lc, firstSeen=fs,
                fitScore=rng.randint(58, 72), location=rng.choice(_F_REMOTE),
                url="https://%s/job/%d-%s" % (host, 10000 + k, slug(title)),
                scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
                sweepStatus="AMBIG", sweepChecked=RUNS[-1],
                dossier=_kdoss(title, "Nur über ein Botwall-Board sichtbar — kanonische Arbeitgeber-Anzeige nicht gefunden."),
                note="Nur über Botwall-Board sichtbar; kanonischer ATS-Link fehlt — selbst nachsehen (🔍-Weg).")
        else:  # eigene Bot-Abwehr (AMBIG) → SELBST NACHSEHEN
            add(company, title, "unverified-needs-manual-check", lc, firstSeen=fs,
                fitScore=rng.randint(48, 72), location=rng.choice(_F_REMOTE),
                scoredBy="sonnet-kurzcheck", livenessConfirmed=False,
                sweepStatus="AMBIG", sweepChecked=RUNS[-1],
                dossier=_kdoss(title, "Karriereseite mit eigener Bot-Abwehr — Live-Status nicht automatisch bestätigbar."),
                note="Eigene Bot-Abwehr auf der Karriereseite — nicht automatisch prüfbar, manuell nachsehen.")

    # 15 extra CLOSED (dead / soft-dead / user decisions — varied)
    _CLOSED = ["closed-dead", "closed-soft-dead", "closed-user-dismissed", "closed-dead",
               "closed-user-checked", "closed-soft-dead", "closed-user-applied"]
    for k in range(15):
        fs, lc = two_runs()
        title = rng.choice(_F_TITLES)
        st = _CLOSED[k % len(_CLOSED)]
        company = fc()
        kw = dict(firstSeen=fs, fitScore=rng.randint(52, 72))
        if st == "closed-dead":
            kw["note"] = "Sweep: HTTP %s — Anzeige offline." % rng.choice(["404", "410"])
        elif st == "closed-soft-dead":
            kw["note"] = "Sweep: leitet auf 'Position besetzt' um."
            if rng.random() < 0.5:
                kw["sweptFrom"] = "unverified"
        elif st == "closed-user-checked":
            kw["userAction"] = "checked"
            kw["note"] = "[Du, %s] passt nicht, andere Ausrichtung." % lc
        elif st == "closed-user-dismissed":
            kw["userAction"] = "dismissed"
            kw["note"] = "[Du, %s] verworfen." % lc
        else:
            kw["userAction"] = "applied"
            kw["applied"] = lc
            kw["note"] = "[Du, %s] beworben." % lc
        add(company, title, st, lc, **kw)

    # 193 extra EXCLUDED (Tier-0/Tier-1 innocuous reasons — the funnel BULK, so Archiv dominates
    # the funnel; NO excluded-criteria ever)
    _EXR = [
        ("Senior %s", "excluded-title:Senior", "Tier-0: Titel enthält Senior — über der Ziel-Seniorität."),
        ("Lead %s", "excluded-title:Lead", "Tier-0: Titel enthält Lead — über der Ziel-Seniorität."),
        ("Principal %s", "excluded-title:Principal", "Tier-0: Titel enthält Principal — über der Ziel-Seniorität."),
        ("Staff %s", "excluded-title:Staff", "Tier-0: Titel enthält Staff — über der Ziel-Seniorität."),
        ("Head of AI (%s)", "excluded-title:Head", "Tier-0: 'Head of' — Führungsrolle über der Ziel-Seniorität."),
        ("Werkstudent %s", "excluded-contract:Werkstudent", "Tier-0: Werkstudentenstelle — keine unbefristete Festanstellung."),
        ("Praktikum %s", "excluded-contract:Praktikum", "Tier-0: Praktikum — keine unbefristete Festanstellung."),
        ("%s (Freelance)", "excluded-contract:Freelance", "Tier-0: Freelance/Honorarbasis — keine Festanstellung."),
        ("%s", "excluded-employer", "Tier-0: Arbeitgeber steht auf der privaten Ausschlussliste (im Bundle, nicht öffentlich)."),
        ("%s", "excluded-duplicate", "Repost der gleichen Anzeige unter neuer Board-ID — als Dublette gefaltet."),
        ("AI Sales Development Representative", "excluded-t1-role:not-ai", "Tier-1: Rolle primär Vertrieb, keine AI-IC-Rolle."),
        ("AI Product Marketing Manager", "excluded-role-offrole", "Tier-1: Rolle primär Marketing/Produkt, keine AI-Engineering-Rolle."),
        ("KI-Trainer / Dozent (m/w/d)", "excluded-role-training", "Rolle ist Bildungsanbieter/Dozent, keine AI-Engineering-Rolle."),
        ("AI Engineer — relocation EU", "excluded-t1-employer:anonymous", "Tier-1: anonymer Vermittler/Relocation-Intermediär."),
    ]
    _EX_BASES = ["AI Engineer", "AI Consultant", "AI Automation Engineer", "KI-Entwickler", "LLM Engineer"]
    for k in range(193):
        fs, lc = even_runs()
        company = fc()
        if k % 4 == 0:  # a location exclusion (too far / on-site)
            city = rng.choice(_F_FAR)
            base = rng.choice(["AI Engineer", "Machine Learning Engineer", "KI-Entwickler"])
            cityname = city.split()[0]
            add(company, "%s (%s)" % (base, city), "excluded-location-%s" % cityname, lc, firstSeen=fs,
                note="Standort %s mit Präsenzpflicht (>50 km), keine Voll-Remote-Option." % cityname)
            continue
        tmpl, status, note = _EXR[k % len(_EXR)]
        title = (tmpl % rng.choice(_EX_BASES)) if "%s" in tmpl else tmpl
        add(company, title, status, lc, firstSeen=fs, note=note)

    # 8 extra Tiefencheck-Rejects (Opus dossier, innocuous reason) → Archiv „Aussortiert (vom Scout)"
    _DCR = [
        ("auf 18 Monate befristet", "Vertrag laut Anzeige auf 18 Monate befristet — keine unbefristete Festanstellung."),
        ("Präsenzpflicht 4 Tage/Woche", "Präsenzpflicht 4 Tage/Woche, >50 km, keine Remote-Option."),
        ("1st-Level-Support-Rolle", "Rolle ist 1st-Level-Support mit KI-Tools, kein Engineering."),
        ("Standort außerhalb des Radius", "Standort außerhalb des 50-km-Radius, keine Voll-Remote-Option."),
    ]
    for k in range(8):
        fs, lc = even_runs()
        title = rng.choice(_F_TITLES)
        fit = rng.randint(52, 66)
        short, why = _DCR[k % len(_DCR)]
        company = fc()
        add(company, title, "excluded-deepcheck", lc, firstSeen=fs,
            fitScore=fit, dateConfirmed=True, date="2025-10-%02d" % rng.randint(15, 29),
            location=rng.choice(_F_REMOTE), scoredBy="opus-deepcheck",
            dossier=_dossier(title, company, fit, "Remote-DE laut Anzeige — aber %s." % short,
                             "Kriterien: geprüft, unkritisch (Fakt).", why, verdikt="ABLEHNEN"),
            note="Tiefencheck: %s" % why)

    # ---- Re-attribute every entry across the 7-day window for a realistic Lauf-Journal ----------
    # The add() calls above set provisional runs; here we OVERRIDE firstSeen/lastChanged so the
    # journal spreads sensibly over the 7 runs (a few Treffer per run, the funnel bulk even) instead
    # of piling everything onto a couple of runs. Untouched: every shown "online seit" date (e.date)
    # and all age logic (e.sweepChecked vs DEMO_NOW) — only the journal grouping changes. An entry
    # never predates the ad it was found from (its run >= e.date), and action dates (applied /
    # "[Du, <date>]") are rewritten to match the final run. Counts stay derived → all totals reconcile.
    _rr = random.Random(SEED ^ 0x51475)

    def _jfam(st):
        st = str(st or "").lower()
        return ("match" if st.startswith("included") else
                "unverified" if st.startswith("unverified") else
                "closed" if st.startswith("closed") else "excluded")

    def _earliest_run(e):
        d = str(e.get("date") or "")[:10]
        if e.get("dateConfirmed") and d:
            for i, rd in enumerate(RUNS):
                if rd >= d:
                    return i
            return len(RUNS) - 1
        return 0

    _newest = len(RUNS) - 1
    # Treffer: round-robin can clump them (a run with +4 while others sit at +2). Instead place each
    # match GREEDILY on the run with the fewest matches so far (respecting the ad date), applied
    # matches pinned to the newest run. That keeps Treffer within ±1 per run and — since Prüfliste is
    # far larger and stays even — Prüfliste >= Treffer on EVERY run (user requirement; equal is ok).
    _match_ct = [0] * len(RUNS)
    _match_run = {}
    _matches = [e for e in seen if str(e.get("status", "")).startswith("included")]
    for e in _matches:
        if e.get("applied"):
            _match_ct[_newest] += 1
            _match_run[id(e)] = _newest
    for e in _matches:
        if e.get("applied"):
            continue
        lo = _earliest_run(e)
        r = min(range(lo, len(RUNS)), key=lambda i: (_match_ct[i], i))
        _match_ct[r] += 1
        _match_run[id(e)] = r
    # "von dir erledigt" (closed-user actions) is BURSTY and never on the first run — on day one
    # there is nothing to have handled yet. Everything else keeps an even round-robin.
    _ERLEDIGT_IDX = [2, 2, 4, 4, 4, 5]
    _rrctr = {}
    _erl = 0
    for e in seen:
        st = str(e.get("status", "")).lower()
        lo = _earliest_run(e)
        if id(e) in _match_run:
            lc = _match_run[id(e)]                   # greedy-even Treffer (incl. applied -> newest)
        elif e.get("applied"):
            lc = _newest                             # a sent application shows in the newest run
        elif st.startswith("closed-user"):
            lc = max(_ERLEDIGT_IDX[_erl % len(_ERLEDIGT_IDX)], lo)  # bursty; never run 0
            _erl += 1
        else:
            fam = _jfam(st)
            span = len(RUNS) - lo
            lc = lo + (_rrctr.get(fam, 0) % span)    # even round-robin (Prüfliste / aussortiert / geschlossen)
            _rrctr[fam] = _rrctr.get(fam, 0) + 1
        if e.get("applied"):
            e["applied"] = RUNS[lc]
        if e.get("note") and "[Du, " in e["note"]:
            e["note"] = re.sub(r"\[Du, \d{4}-\d{2}-\d{2}\]", "[Du, %s]" % RUNS[lc], e["note"], count=1)
        e["lastChanged"] = RUNS[lc]
        e["firstSeen"] = RUNS[_rr.randint(lo, lc)]

    # ---- _meta with per-run records (counts computed from entries → always consistent) ------
    def family(status):
        s = str(status or "").lower()
        if s.startswith("included"):
            return "match"
        if s.startswith("unverified"):
            return "unverified"
        if s.startswith("closed"):
            return "closed"
        return "excluded"

    runs = []
    for rid in RUNS:
        counts = {"match": 0, "unverified": 0, "closed": 0, "excluded": 0}
        for e in seen:
            if e.get("lastChanged") == rid:
                counts[family(e.get("status"))] += 1
        rec = {"id": rid, "date": rid, "label": "DEMO-Lauf %s (fiktive Daten)" % rid,
               "note": "", "counts": counts, "engine": "ai-job-search-v2-deepcheck",
               "tokensSpent": TOKENS[rid]}
        if rid in PASSSTATS:
            rec["passStats"] = PASSSTATS[rid]
        if rid in BLOCKED_HOSTS:
            rec["blockedHosts"] = BLOCKED_HOSTS[rid]
        if rid == RUNS[-1]:
            rec["pruefStats"] = dict(PRUEFSTATS)
        runs.append(rec)

    meta = {
        "profile": "DEMO-DATEN (fiktiv) — Junior AI Engineer / AI Consultant / AI Automation "
                   "Specialist, remote-DE oder ≤50 km, unbefristet",
        "lastRun": RUNS[-1],
        "runs": runs,
        "hostVerdicts": {k: dict(v) for k, v in sorted(HOST_VERDICTS.items())},
    }

    # ---- demo-only payload (popped by build_demo.py, injected as window globals) -------------
    # Bewerbungsstatus-Extrakt: same PII-free whitelist shape as applog.py --status-export.
    # Firms deliberately reference seen[] companies so the Abgleich-Chips render:
    #   * Nova Semantic / Elowen Tech — role-hit ("laut Log beworben am …")
    #   * Palewind Systems — company-only hit (warnt auf der Initiativ-Karte)
    applog = {
        "generated": "2025-11-07",
        "followupDays": 14,
        "entries": [
            {"key": "nova semantic", "firma": "Nova Semantic",
             "rolle": "Junior AI Engineer (m/w/d)", "standort": "Remote (DE)",
             "datum": "2025-11-06", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "elowen tech", "firma": "Elowen Tech",
             "rolle": "AI Automation Engineer (Entry)", "standort": "Remote (DE)",
             "datum": "2025-11-05", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "palewind systems", "firma": "Palewind Systems",
             "rolle": "Machine Learning Engineer (Data)", "standort": "Remote (DE)",
             "datum": "2025-10-20", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "windmere cortex", "firma": "Windmere Cortex",
             "rolle": "KI-Projektingenieur (m/w/d)", "standort": "Leipzig / Remote",
             "datum": "2025-10-05", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "bellstrom automata", "firma": "Bellstrom Automata",
             "rolle": "AI Engineer (Conversational)", "standort": "Remote (DE)",
             "datum": "2025-10-12", "status": "gespraech", "rueckmeldung": True, "termin": "2025-11-12"},
            {"key": "crestervine", "firma": "Crestervine",
             "rolle": "GenAI Developer (m/w/d)", "standort": "Halle (Saale) / hybrid",
             "datum": "2025-10-08", "status": "absage", "rueckmeldung": True, "termin": None},
            {"key": "opaline works", "firma": "Opaline Works",
             "rolle": "KI-Werkzeugentwickler (m/w/d)", "standort": "Remote (DE)",
             "datum": "2025-10-02", "status": "zurueckgezogen", "rueckmeldung": False, "termin": None},
            {"key": "talvane systems", "firma": "Talvane Systems",
             "rolle": "AI Engineer (m/w/d)", "standort": "Remote (DE)",
             "datum": "2025-11-05", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "norquist ai", "firma": "Norquist AI",
             "rolle": "AI Automation Engineer", "standort": "Remote (DE)",
             "datum": "2025-10-16", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "bexmoor digital", "firma": "Bexmoor Digital",
             "rolle": "GenAI Engineer (m/w/d)", "standort": "Leipzig / Remote",
             "datum": "2025-10-18", "status": "gespraech", "rueckmeldung": True, "termin": "2025-11-14"},
            {"key": "ferrolux labs", "firma": "Ferrolux Labs",
             "rolle": "LLM Engineer (m/w/d)", "standort": "Remote (DE)",
             "datum": "2025-10-11", "status": "absage", "rueckmeldung": True, "termin": None},
            {"key": "corvane works", "firma": "Corvane Works",
             "rolle": "AI Consultant (Junior)", "standort": "Remote (DE)",
             "datum": "2025-11-04", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "halgrove cortex", "firma": "Halgrove Cortex",
             "rolle": "KI-Entwickler (m/w/d)", "standort": "Halle (Saale) / hybrid",
             "datum": "2025-10-13", "status": "wartend", "rueckmeldung": False, "termin": None},
            {"key": "pindar analytics", "firma": "Pindar Analytics",
             "rolle": "AI Automation Specialist (m/w/d)", "standort": "Remote (DE)",
             "datum": "2025-10-06", "status": "zurueckgezogen", "rueckmeldung": False, "termin": None},
        ],
    }
    demo = {
        "now": DEMO_NOW,
        "applog": applog,
        "allowlist": list(DEMO_ALLOWLIST),
        "neverlist": list(DEMO_NEVERLIST),
        "door": build_door_state(),
    }
    # Seed 3 marks so neither tab badge starts at 0: two „bewerben" (they fill the Vorgemerkt
    # block in Bewerbungen) and one „merken" (the shortlist tab). Marks are LOCAL browser intent
    # — not part of the seen/door data — so build_demo bakes them as window.__DEMO_MARKS__.
    # Pick open Treffer that are NOT applied and whose company is NOT in the door letter pipeline
    # (the Vorgemerkt block hides jobs with an active Brief-Vorgang, matched by company/URL).
    door_companies = {j.get("company") for j in demo["door"].get("jobs", {}).values()}
    marks = {}
    for e in seen:
        if len(marks) >= 3:
            break
        if (str(e.get("status", "")).startswith("included") and not e.get("applied")
                and e.get("company") not in door_companies and e.get("url")):
            kind = "merken" if len(marks) == 2 else "bewerben"
            marks[e["url"]] = {"mark": kind, "date": RUNS[-1]}
    demo["marks"] = marks
    return {"_meta": meta, "seen": seen, "_demo": demo}


# Fictional applicant persona for the demo cover letters. NEVER the real name/handle/city/CV:
# a public showcase must not carry them, and the banner marks the whole page synthetic. The
# address/phone are obvious placeholders, the e-mail sits on example.com, the GitHub handle is
# generic (no "Automation"/"jobscout-door", so no private-repo pointer), and every CV fact
# (degree, school, employer, tools, thesis, side project) is invented and deliberately
# unrelated to any real applicant — a fully-formed but fictional person.
PERSONA_NAME = "Jonas Berg"
PERSONA_STREET = "Musterweg 12"
PERSONA_PLZ = "04103"
PERSONA_CITY = "Beispielstadt"
PERSONA_PHONE = "0151 2345678"
PERSONA_EMAIL = "jonas.berg@example.com"
PERSONA_GH = "github.com/jonasberg-dev/belegpruefer"
PERSONA_DEGREE = "Masterstudium der Angewandten Informatik"
PERSONA_SCHOOL = "Technischen Hochschule Weststadt"   # fictional
PERSONA_GRADE = "1,9"
PERSONA_GRAD_MONTH = "September 2025"
PERSONA_EMPLOYER = "Kettner Datentechnik GmbH"   # fictional employer
PERSONA_WORKSPAN = "März 2023 bis August 2025"
PERSONA_THESIS = "Automatische Einordnung von Support-Anfragen mit vortrainierten Sprachmodellen"
PERSONA_THESIS_GRADE = "1,7"
_Q1, _Q2 = "„", "“"                    # German typographic quotes (never ASCII ")
_MONTHS_DE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
              "September", "Oktober", "November", "Dezember"]

# Fictional recipients (one per company whose door job carries a letter — open rounds show the
# current draft, finished letters the final text). Personal Anrede addressing the named
# contact. Placeholder PLZ (not real).
RECIPIENTS = {
    "Verolix Labs": {"legal": "Verolix Labs GmbH", "contact": "Frau Dr. Annika Falk",
                     "anrede": "Sehr geehrte Frau Dr. Falk,",
                     "street": "Innovationsweg 4", "city": "40000 Musterstadt"},
    "Brightloom": {"legal": "Brightloom GmbH", "contact": "Herrn Michael Kern",
                   "anrede": "Sehr geehrter Herr Kern,",
                   "street": "Lindenallee 21", "city": "50000 Beispielstadt"},
    "Nova Semantic": {"legal": "Nova Semantic GmbH", "contact": "Frau Jana Roth",
                      "anrede": "Sehr geehrte Frau Roth,",
                      "street": "Parkstraße 8", "city": "20000 Musterstadt"},
    "Cortexa Systems": {"legal": "Cortexa Systems GmbH", "contact": "Herrn Tobias Wenzel",
                        "anrede": "Sehr geehrter Herr Wenzel,",
                        "street": "Hafenring 3", "city": "30000 Beispielstadt"},
}


def _city_date(iso):
    """'2025-11-06...' -> 'Beispielstadt, 6. November 2025' (deterministic German Ort/Datum
    head; no locale dependency)."""
    y, m, d = int(iso[0:4]), int(iso[5:7]), int(iso[8:10])
    return "%s, %d. %s %d" % (PERSONA_CITY, d, _MONTHS_DE[m - 1], y)


def ab_round(company, role, focus):
    """An option round as the door portal renders one: per decision the generator proposes a few
    interchangeable sentences, each with a one-line rationale, and the user picks one. Invented
    for this demo — two decisions ("Schwerpunkt": does the letter present the applicant as an
    engineer or as an automation specialist, and "Bezug zum Unternehmen": the one sentence that
    must not read generic) plus a short companyInfo profile so the options can be judged in
    context. Codes carry the part number ("1A", "2C") because the letter is assembled from the
    picked codes; the recommendation is pre-selected. All texts are fictional demo filler."""
    return {"n": 1, "companyInfo": [
        "%s: gründergeführtes Software-Unternehmen, Kernthema %s." % (company, focus),
        "Kleines Produktteam (laut Anzeige ~20 Personen), Entscheidungen direkt mit den Gründern.",
        "Die Anzeige nennt als Ziel, manuelle Abläufe durch skalierbare Systeme zu ersetzen.",
    ], "parts": [
        {"num": 1, "name": "Schwerpunkt", "recommendation": "1A", "selected": "1A",
         "why": "Die Anzeige beschreibt überwiegend Bau und Betrieb einzelner Dienste, weniger "
                "das Verketten fertiger Bausteine — also die Engineer-Fassung.",
         "options": [
             {"code": "1A", "label": "Engineer",
              "text": "Am liebsten arbeite ich dort, wo eine Idee zu einem Dienst wird, der auch "
                      "nach dem ersten Monat noch zuverlässig läuft.",
              "why": "Für Rollen, in denen selbst gebaut und betrieben wird."},
             {"code": "1B", "label": "Automation",
              "text": "Mich interessiert vor allem, wiederkehrende Handgriffe in überprüfbare "
                      "Abläufe zu verwandeln, bei denen am Ende jemand nur noch zustimmt.",
              "why": "Für Rollen, deren Kern das Automatisieren bestehender Abläufe ist."}]},
        {"num": 2, "name": "Bezug zum Unternehmen", "recommendation": "2B", "selected": "2B",
         "why": "Der Bezugssatz greift die Anzeige konkret auf und zeigt, dass die Bewerbung "
                "nicht generisch ist.",
         "options": [
             {"code": "2A", "text": "Ihr Schwerpunkt auf %s trifft genau den Bereich, in dem ich "
                                    "zuletzt gearbeitet habe." % focus,
              "why": "Deckt den fachlichen Schwerpunkt der Anzeige ab."},
             {"code": "2B", "text": "Dass %s Automatisierung als Produkt denkt und nicht als "
                                    "Nebenprodukt, halte ich für die schwierigere und "
                                    "interessantere Aufgabe." % company,
              "why": "Nennt %s direkt und bezieht sich auf das Produktziel der Anzeige." % company},
             {"code": "2C", "text": "An der Ausschreibung spricht mich an, dass Ergebnisse messbar "
                                    "sein sollen und nicht nur vorführbar.",
              "why": "Greift den Qualitätsanspruch der Anzeige auf."},
             {"code": "2D", "text": "In einem Team dieser Größe ganze Abläufe zu verantworten, "
                                    "entspricht meiner bisherigen Arbeitsweise.",
              "why": "Greift die Teamgröße aus dem Steckbrief auf."},
             {"code": "2E", "text": "Die Verbindung aus %s und Produktarbeit bei %s deckt sich mit "
                                    "dem, worauf ich hinarbeite." % (focus, company),
              "why": "Verbindet Schwerpunkt und Produktkontext von %s." % company},
             {"code": "2F", "text": "Dass bei %s Werkzeuge nach Nutzen ausgewählt werden, lese ich "
                                    "aus der Anzeige heraus und halte es für den richtigen "
                                    "Maßstab." % company,
              "why": "Nimmt die Werkzeug-Freiheit aus der Anzeige auf."}]},
    ]}


def full_letter(company, role, focus, iso, rec):
    """A complete one-page cover letter as the door portal renders it: sender line, recipient
    block, Ort/Datum, subject, personal Anrede, three body paragraphs and the signature. The
    sentences picked in ab_round() are woven in, so a viewer who clicks through a round
    recognises them in the letter. The applicant, the employer, the tools, the thesis and the
    side project are all invented for this demo."""
    sender = "%s · %s · %s %s · Telefon: %s · E-Mail: %s" % (
        PERSONA_NAME, PERSONA_STREET, PERSONA_PLZ, PERSONA_CITY, PERSONA_PHONE, PERSONA_EMAIL)
    recipient = "%s · %s · %s · %s" % (rec["legal"], rec["contact"], rec["street"], rec["city"])
    thesis_q = _Q1 + PERSONA_THESIS + _Q2
    return "\n\n".join([
        sender,
        recipient,
        _city_date(iso),
        "Bewerbung als %s" % role,
        rec["anrede"],
        # Absatz 1: Anlass + der in Teil 1 gewählte Schwerpunktsatz (1A) + Abschluss
        "Ihre Stellenanzeige als %s habe ich mit Interesse gelesen. Am liebsten arbeite ich dort, "
        "wo eine Idee zu einem Dienst wird, der auch nach dem ersten Monat noch zuverlässig läuft "
        "— und genau danach klingt die beschriebene Aufgabe rund um %s. Mein %s an der %s habe "
        "ich im %s mit der Note %s abgeschlossen, die Abschlussarbeit %s wurde mit %s bewertet." % (
            role, focus, PERSONA_DEGREE, PERSONA_SCHOOL, PERSONA_GRAD_MONTH, PERSONA_GRADE,
            thesis_q, PERSONA_THESIS_GRADE),
        # Absatz 2: Praxis, mit anderen Werkzeugen als im Studium
        "Von %s war ich bei der %s als studentische Hilfskraft in der Datenintegration "
        "beschäftigt. Dort habe ich Auswertungsdienste in Python mit FastAPI gebaut, längere "
        "Aufgaben über Celery aus dem Anfrageweg genommen, Ergebnisse in PostgreSQL abgelegt und "
        "der Fachabteilung eine schlanke Oberfläche mit Streamlit an die Hand gegeben. Für die "
        "Einordnung von Freitexten kamen vortrainierte Modelle von Hugging Face zum Einsatz." % (
            PERSONA_WORKSPAN, PERSONA_EMPLOYER),
        # Absatz 3: der in Teil 2 gewählte Bezugssatz (2B) + Projektbeleg + Verfügbarkeit
        "Dass %s Automatisierung als Produkt denkt und nicht als Nebenprodukt, halte ich für die "
        "schwierigere und interessantere Aufgabe. Wie ich arbeite, lässt sich an einem privaten "
        "Projekt ablesen: einem kleinen Dienst, der eingehende PDF-Rechnungen ausliest, die "
        "Positionen gegen die Bestellung hält und nur bei Abweichungen meldet (%s). Anfangen "
        "kann ich ab sofort; über ein Gespräch würde ich mich freuen." % (company, PERSONA_GH),
        "Mit freundlichen Grüßen",
        PERSONA_NAME,
    ])


def build_door_state():
    """Synthetic Bewerbungs-Tür state — the shape door.gs returns (action=state), consumed by
    the dashboard's portal (window.__DOOR_DEMO__.state). It powers the Bewerbungen tab's
    „Briefe — du bist dran" queue and the clickable Optionsrunde / letter views, so the demo
    looks like the connected door dashboard instead of the „Tür verbinden" setup card, and it
    walks the full letter lifecycle: two open option rounds (Teil 1 „Schwerpunkt",
    Teil 2 „Bezug zum Unternehmen"), one finished letter ready to send, two runs in
    progress, one already sent.

    Timestamps are anchored to DEMO_NOW (frozen clock) so the relative labels („gestern",
    „vor 3 Tagen") render deterministically. Phases → buckets: round/final = „du bist dran",
    sent = „Erledigte Briefe", everything else = „Läuft gerade". All companies are from the
    fictional COMPANIES list; all URLs sit on example.org; the letter persona is fictional."""
    def durl(company, title):
        return "https://careers.%s.example.org/%s" % (slug(company), slug(title))

    assum_remote = ["Ziel: unbefristete Junior-Rolle, Voll-Remote DE.",
                    "Empfängeradresse über das offizielle Impressum geprüft.",
                    "Projektlink wird im Schlussabsatz genannt.",
                    "Kein Gehaltswunsch genannt (nur auf ausdrückliche Nachfrage)."]

    # (id, company, role/title, fit, focus, ref, phase, updated, extras)
    specs = [
        ("nova-semantic-jr-ai-engineer", "Nova Semantic", "Junior AI Engineer (m/w/d)", 82,
         "LLM-Orchestrierung", "AI-2411", "round", "2025-11-07T07:05:00", {"assumptions": assum_remote}),
        ("cortexa-ai-automation-engineer", "Cortexa Systems", "AI Automation Engineer", 66,
         "Workflow-Automatisierung", "CX-0087", "round", "2025-11-06T16:20:00",
         {"assumptions": assum_remote[:3]}),
        ("verolix-ai-consultant-junior", "Verolix Labs", "AI Consultant (Junior)", 74,
         "KI-Beratung", "VX-1180", "final", "2025-11-06T09:00:00",
         {"assumptions": assum_remote}),
        ("quantid-junior-llm-engineer", "Quantid Robotics", "Junior LLM Engineer", 66,
         "RAG-Pipelines", "QR-0042", "requested", "2025-11-07T08:57:00", {}),
        ("aurelio-applied-ai-engineer", "Aurelio Vision", "Applied AI Engineer", 68,
         "Agenten-Workflows", "AV-3310", "pdf-requested", "2025-11-07T08:30:00", {}),
        ("brightloom-ki-berater", "Brightloom", "KI Berater (m/w/d)", 57,
         "KI-gestützte Prozesse", "BL-0203", "sent", "2025-11-05T11:00:00", {}),
    ]
    jobs, queue = {}, []
    for jid, company, role, fit, focus, ref, phase, updated, extra in specs:
        url = durl(company, role)
        job = {"url": url, "company": company, "title": role, "phase": phase, "updated": updated}
        if phase == "round":
            # an open round shows the CURRENT letter draft below the options
            job["round"] = ab_round(company, role, focus)
            job["letterText"] = full_letter(company, role, focus, updated[:10], RECIPIENTS[company])
        elif phase in ("final", "sent"):
            job["letterText"] = full_letter(company, role, focus, updated[:10], RECIPIENTS[company])
        job.update(extra)
        jobs[jid] = job
        # queue carries the fit number for the list row; leave ONE without a queue entry so a
        # „–" renders too (a just-opened posting has no fit yet).
        if phase != "pdf-requested":
            queue.append({"id": jid, "url": url, "company": company, "title": role, "fitScore": fit})
    return {"ok": True, "jobs": jobs, "queue": queue}


def render(db):
    return json.dumps(db, ensure_ascii=False, indent=2) + "\n"


def main():
    if "--selftest" in sys.argv:
        return selftest()
    open(OUT, "w", encoding="utf-8").write(render(build_db()))
    db = build_db()
    print("make_demo_data: wrote %s — %d synthetic entries, %d runs, %d Bewerbungslog-Zeilen, %d Tür-Vorgänge."
          % (os.path.basename(OUT), len(db["seen"]), len(db["_meta"]["runs"]),
             len(db["_demo"]["applog"]["entries"]), len(db["_demo"]["door"]["jobs"])))
    return 0


def _covered(host, patterns):
    """allowlistCoveredBy() twin (dashboard.html): exact host or suffix, '*.' prefix aware."""
    for p in patterns:
        p = str(p or "").lower()
        d = p[2:] if p.startswith("*.") else p
        if host == d or host.endswith("." + d):
            return True
    return False


def selftest():
    fails = []

    def expect(name, cond):
        if not cond:
            fails.append(name)

    db = build_db()
    seen = db["seen"]
    demo = db["_demo"]
    now = datetime.datetime.fromisoformat(demo["now"])

    def days_old(iso):
        try:
            return (now - datetime.datetime.fromisoformat(str(iso) + "T00:00:00")).days
        except ValueError:
            return None

    def on_example(hh):
        return bool(re.search(r"(^|\.)example\.(com|org|net)$", hh))

    # (c) determinism: two independent builds render byte-identical
    expect("determinism-byte-identical", render(build_db()) == render(build_db()))

    # (+) structural coverage
    fams = set()
    for e in seen:
        s = str(e.get("status", "")).lower()
        fams.add("match" if s.startswith("included") else
                 "unverified" if s.startswith("unverified") else
                 "closed" if s.startswith("closed") else "excluded")
    expect("all-families-present", fams == {"match", "unverified", "closed", "excluded"})
    matches = [e for e in seen if str(e.get("status", "")).startswith("included")]
    expect(">=3-matches", len(matches) >= 3)
    for e in matches:
        d, f = e.get("dossier", ""), e.get("fitScore")
        expect("match-dossier-valid:%s" % e["company"],
               isinstance(d, str) and len(d) >= 150 and "stelle" in d.lower())
        expect("match-fit-band:%s" % e["company"], isinstance(f, (int, float)) and 55 <= f <= 85)
    expect("has-included-caution", any(e["status"] == "included-caution" for e in seen))
    expect("has-supersededUrls", any(e.get("supersededUrls") for e in seen))
    expect("has-applied+letter", any(e.get("applied") and e.get("letterRequested") for e in seen))
    expect("has-swept-closed", any(str(e.get("status", "")).startswith("closed") and e.get("sweptFrom") for e in seen))
    expect("has-closed-user", any(str(e.get("status", "")).startswith("closed-user-") for e in seen))
    expect("has-excluded-t1", any(str(e.get("status", "")).startswith("excluded-t1-") for e in seen))

    # ---- NUMBER CONSISTENCY: every displayed aggregate derives from the same entries, so all
    #      totals reconcile (the user's "die Zahlen müssen überall zusammen aufgehen"). Lock it. --
    def _fam(st):
        st = str(st or "").lower()
        return ("match" if st.startswith("included") else
                "unverified" if st.startswith("unverified") else
                "closed" if st.startswith("closed") else "excluded")
    _runs = db["_meta"]["runs"]
    _run_ids = {r["id"] for r in _runs}
    # every entry lands under a known run (else it vanishes from the per-run feed)
    expect("every-entry-in-a-run", all(e.get("lastChanged") in _run_ids for e in seen))
    _sum = {"match": 0, "unverified": 0, "closed": 0, "excluded": 0}
    for r in _runs:
        _recount = {"match": 0, "unverified": 0, "closed": 0, "excluded": 0}
        for e in seen:
            if e.get("lastChanged") == r["id"]:
                _recount[_fam(e.get("status"))] += 1
        expect("run-counts-reconcile:%s" % r["id"], r["counts"] == _recount)
        for _k, _v in r["counts"].items():
            _sum[_k] += _v
    _total = {"match": 0, "unverified": 0, "closed": 0, "excluded": 0}
    for e in seen:
        _total[_fam(e.get("status"))] += 1
    # sum of per-run counts == totals per family == len(seen): nothing lost or double-counted
    expect("per-run-sums-equal-totals", _sum == _total)
    expect("grand-total-equals-seen", sum(_sum.values()) == len(seen))
    # journal sanity: the 7-day window renders 7 runs and no single run dumps an unrealistic pile
    # of Treffer (the "zu übertrieben" fix) — matches spread a few per run.
    expect("has-7-runs", len(_runs) == 7)
    _mpr = {}
    for e in seen:
        if str(e.get("status", "")).startswith("included"):
            _mpr[e["lastChanged"]] = _mpr.get(e["lastChanged"], 0) + 1
    expect("no-treffer-pileup", all(v <= 5 for v in _mpr.values()))
    # "von dir erledigt" is bursty and never on the first run (nothing handled on day one yet)
    _erlr = {}
    for e in seen:
        if str(e.get("status", "")).startswith("closed-user"):
            _erlr[e["lastChanged"]] = _erlr.get(e["lastChanged"], 0) + 1
    expect("no-erledigt-on-first-run", _erlr.get(RUNS[0], 0) == 0)
    expect("erledigt-is-bursty", any(v == 0 for v in [_erlr.get(r, 0) for r in RUNS[1:]]))
    # Treffer + Prüfliste are evenly spread (±1 per run), and Prüfliste is never below Treffer
    # on any run (user requirement 2026-07; equal is allowed).
    _tpr = {r: 0 for r in RUNS}
    _ppr = {r: 0 for r in RUNS}
    for e in seen:
        s = str(e.get("status", "")).lower()
        if s.startswith("included"):
            _tpr[e["lastChanged"]] += 1
        elif s.startswith("unverified"):
            _ppr[e["lastChanged"]] += 1
    expect("pruef>=treffer-per-run", all(_ppr[r] >= _tpr[r] for r in RUNS))
    expect("treffer-even", max(_tpr.values()) - min(_tpr.values()) <= 1)
    expect("pruef-even", max(_ppr.values()) - min(_ppr.values()) <= 1)

    # ---- Zwei-Haufen coverage (one representative per display class) ------------------------
    open_unv = [e for e in seen if str(e.get("status", "")).startswith("unverified")]
    never, mirror = demo["neverlist"], demo["allowlist"]
    hv = db["_meta"]["hostVerdicts"]

    def h(e):
        return host_of(e.get("url", ""))

    def opus(e):
        return e.get("scoredBy") == "opus-deepcheck"

    expect("pruef>=10-open", len(open_unv) >= 10)
    expect("class-belegt-below-50", any(opus(e) and e.get("livenessConfirmed") and
                                        e.get("locationConfirmed") and e.get("criteriaConfirmed") and
                                        40 <= e.get("fitScore", 0) < 50 for e in open_unv))
    expect("class-belegt-gate-open", any(opus(e) and e.get("locationConfirmed") is False for e in open_unv))
    expect("class-botwall-never", any(_covered(h(e), never) for e in open_unv))
    expect("class-botwall-nein", any(hv.get(h(e), {}).get("v") == "NEIN" for e in open_unv))
    expect("class-ambig", any(e.get("sweepStatus") == "AMBIG" and not _covered(h(e), never)
                              for e in open_unv))
    chron = [e for e in open_unv if e.get("sweepStatus") == "UNKNOWN"]
    expect("class-chronisch", any((days_old(e.get("sweepChecked")) or 0) >= 7 for e in chron))
    expect("class-unknown-young", any(0 <= (days_old(e.get("sweepChecked")) or 99) < 7 for e in chron))
    expect("class-notfound", any(e.get("sweepStatus") == "LIVE" and e.get("upgradeChecked") and
                                 (days_old(e.get("sweepChecked")) or 0) >= 7 and
                                 str(e.get("url", "")).rstrip("/").endswith("/jobs")
                                 for e in open_unv))
    expect("class-allowlist", any(e.get("sweepStatus") == "BLOCKED" and not _covered(h(e), mirror)
                                  and hv.get(h(e), {}).get("v") == "SAUBER" for e in open_unv))
    expect("class-live-harvest", any(e.get("sweepStatus") == "LIVE" and not e.get("upgradeChecked")
                                     and not _covered(h(e), never) and e.get("scoredBy") != "opus-deepcheck"
                                     for e in open_unv))
    expect("class-frisch", any("sweepStatus" not in e for e in open_unv))
    expect("class-dc-requested", any(e.get("deepcheckRequested") for e in open_unv))
    expect("class-criteria-missing", any("CRITERIA-MISSING" in str(e.get("status", "")) for e in open_unv))
    # drift-frei: der Host mit veraltetem BLOCKED-Stempel darf im letzten Engine-Lauf NICHT
    # mehr als blockiert gemeldet sein (sonst zeigte das Dashboard "Allowliste aktualisieren").
    last_blocked = [x.lower() for x in BLOCKED_HOSTS.get(RUNS[-1], [])]
    for e in open_unv:
        if e.get("sweepStatus") == "BLOCKED" and _covered(h(e), mirror):
            expect("no-drift:%s" % h(e), h(e) not in last_blocked and not _covered(h(e), last_blocked))

    # ---- Initiativ-Kandidaten (Archiv): tote Ex-Treffer mit Fit >= 75 -----------------------
    inits = [e for e in seen if str(e.get("status", "")).startswith("closed")
             and e["status"] != "closed-user-dismissed"
             and str(e.get("sweptFrom", "")).startswith("included")
             and e.get("fitScore", 0) >= 75]
    expect(">=2-initiativ", len(inits) >= 2)

    # PRIVACY: the public demo must NEVER reveal WHICH criteria are excluded, and must not carry an
    # opaque scout-side reject reason. Rather than list the sensitive words in this committed
    # file (that would leak them itself), we constrain every excluded status to an innocuous
    # ALLOWLIST, and the deepcheck/belowfloor notes to explicitly innocuous reason families
    # (Vertragsart / Standort / Rolle / Fit-Grenze / Anonym).
    ALLOWED_EXCLUDED = ("excluded-title:", "excluded-seniority", "excluded-location", "excluded-contract:",
                        "excluded-role-", "excluded-employer", "excluded-duplicate", "excluded-training",
                        "excluded-t1-role:", "excluded-t1-employer:",
                        "excluded-deepcheck", "excluded-belowfloor", "excluded-anonymous")
    INNOCUOUS_NOTE = re.compile(r"befristet|präsenz|standort|radius|support|fit \d+|anonym", re.I)
    # A private criterion's classification fields must never appear on a demo entry. Their names are
    # themselves sensitive, so they are NOT spelled in this committed file — the guard regex is loaded
    # from a git-ignored scrub vocabulary in the production repo (job-scout/.showcase-scrub-vocab,
    # shared with build_demo.py, outside showcase/ so the publish step never copies it). Present -> full
    # check; absent on a public checkout -> skipped with a note, like the overlap checks below.
    _scrub_vocab = os.path.join(HERE, "..", "job-scout", ".showcase-scrub-vocab")
    _priv_field_rx = None
    if os.path.exists(_scrub_vocab):
        for _ln in open(_scrub_vocab, encoding="utf-8"):
            _ln = _ln.strip()
            if _ln.startswith("EXTRA="):
                try:
                    _priv_field_rx = re.compile(_ln.split("=", 1)[1].strip())
                except re.error:
                    _priv_field_rx = None
    for e in seen:
        st = str(e.get("status", "")).lower()
        if st.startswith("excluded"):
            expect("innocuous-excluded-reason:%s" % e.get("company"),
                   any(st.startswith(a) for a in ALLOWED_EXCLUDED))
            if st.startswith(("excluded-deepcheck", "excluded-belowfloor", "excluded-anonymous")):
                expect("innocuous-dc-note:%s" % e.get("company"),
                       bool(INNOCUOUS_NOTE.search(str(e.get("note", "")))))
                expect("dc-has-dossier:%s" % e.get("company"), len(str(e.get("dossier", ""))) >= 150)
        # a private classification field must never ride along on a demo entry (regex loaded above)
        if _priv_field_rx:
            expect("no-private-fields:%s" % e.get("company"),
                   not any(_priv_field_rx.search(k) for k in e.keys()))
    if _priv_field_rx is None:
        print("  note: scrub vocab absent — private-field check skipped (public checkout).")
    expect("has-belowfloor", any(e.get("status") == "excluded-belowfloor" and
                                 (e.get("fitScore") or 99) < 40 and opus(e) for e in seen))
    expect("has-anonymous", any(e.get("status") == "excluded-anonymous" for e in seen))
    for e in seen:
        if e.get("status") == "excluded-anonymous":
            expect("anon-company-shape", bool(re.match(
                r"^(unknown|unbekannt|anonym|confidential)\s*(\(.*\))?$", e.get("company", ""), re.I)))
    expect("has-sonnet-kurzcheck", any(e.get("scoredBy") == "sonnet-kurzcheck" for e in seen))
    expect("has-kurzfitscore", any("kurzFitScore" in e for e in seen))
    expect("has-passStats", any("passStats" in r for r in db["_meta"]["runs"]))
    expect("has-tokensSpent", all("tokensSpent" in r for r in db["_meta"]["runs"]))
    expect("has-engine", all(r.get("engine") for r in db["_meta"]["runs"]))
    expect("has-blockedHosts", any(r.get("blockedHosts") for r in db["_meta"]["runs"]))
    last = db["_meta"]["runs"][-1]
    expect("pruefstats-healthy", last.get("pruefStats") == {"harvestGap": 0, "staleFresh": 0})
    # der SAUBER-Host muss im letzten Engine-Lauf gemeldet sein (sonst kein Copy-Block-Kandidat)
    expect("sauber-host-in-last-run", any(hv.get(x, {}).get("v") == "SAUBER" for x in last.get("blockedHosts", [])))

    # ---- demo door state (Bewerbungs-Tür preview) --------------------------------------------
    door = demo["door"]
    jobs = door.get("jobs", {})
    queue = door.get("queue", [])
    PHASES = {"requested", "revising", "pdf-requested", "round", "final", "sent"}
    expect("door-ok", door.get("ok") is True)
    expect("door>=5-jobs", len(jobs) >= 5)
    expect("door-phase-vocab", all(j.get("phase") in PHASES for j in jobs.values()))
    phs = {j["phase"] for j in jobs.values()}
    expect("door-has-round", "round" in phs)
    expect("door-has-final", "final" in phs)
    expect("door-has-sent", "sent" in phs)
    expect("door-has-running", bool(phs & {"requested", "revising", "pdf-requested"}))
    expect("door-queue-ids-valid", all(q.get("id") in jobs for q in queue))
    expect("door-queue-has-fit", any(isinstance(q.get("fitScore"), int) for q in queue))
    expect("door-one-without-queue", len(queue) < len(jobs))   # a „–" row exists
    # The demo option round: exactly TWO decisions — Teil 1 „Schwerpunkt" (which experience the
    # letter leads with) and Teil 2 „Bezug zum Unternehmen" (the sentence that must not read
    # generic) — plus a companyInfo profile the GUI shows above the options. Codes carry the part
    # number, because the letter is assembled from the picked codes. Every option must state a
    # reason, and the recommendation must be one of the offered codes.
    rounds = [j["round"] for j in jobs.values() if j.get("round")]
    expect("door->=2-rounds", len(rounds) >= 2)
    for ri, rd in enumerate(rounds):
        parts = rd.get("parts", [])
        expect("round-2-parts:%d" % ri, len(parts) == 2)
        expect("round-part-names:%d" % ri,
               [p.get("name") for p in parts] == ["Schwerpunkt", "Bezug zum Unternehmen"])
        expect("round-companyinfo:%d" % ri, bool(rd.get("companyInfo")))
        for pt in parts:
            codes = [o["code"] for o in pt.get("options", [])]
            want = [str(pt.get("num")) + let for let in "ABCDEFGHIJ"][:len(codes)]
            expect("round-full-codes:%d#%s" % (ri, pt.get("num")), codes == want and codes)
            expect("round-rec-valid:%d#%s" % (ri, pt.get("num")), pt.get("recommendation") in codes)
            expect("round-selected-valid:%d#%s" % (ri, pt.get("num")), pt.get("selected") in codes)
            expect("round-why:%d#%s" % (ri, pt.get("num")), bool(pt.get("why")))
            expect("round-option-whys:%d#%s" % (ri, pt.get("num")),
                   all(o.get("why") for o in pt.get("options", [])))
            expect("round-option-texts:%d#%s" % (ri, pt.get("num")),
                   all(len(o.get("text", "")) >= 40 for o in pt.get("options", [])))
        focus_part, ref_part = parts[0], parts[1]
        expect("round-2-schwerpunkte:%d" % ri, len(focus_part["options"]) == 2)
        expect("round-schwerpunkt-labels:%d" % ri,
               [o.get("label") for o in focus_part["options"]] == ["Engineer", "Automation"])
        expect("round->=6-bezugssaetze:%d" % ri, len(ref_part["options"]) >= 6)
        # the point of Teil 2: at least half the options name the employer or its focus, so the
        # sentence cannot be swapped into any other application unchanged
        named = [o for o in ref_part["options"]
                 if any(w in o["text"] for w in (rd["companyInfo"][0].split(":")[0],))]
        expect("round-bezug-named:%d" % ri, len(named) * 2 >= len(ref_part["options"]))
    # letters must be COMPLETE: address block, Ort/Datum, personal
    # Anrede, a rich fictional CV (Studium+Note, Werkstudenten-Werdegang with concrete tools,
    # Bachelorarbeit), the GitHub Belegsatz, availability and signature — many paragraphs.
    letters = [j["letterText"] for j in jobs.values() if j.get("letterText")]
    expect("door->=2-letters", len(letters) >= 2)
    for li, lt in enumerate(letters):
        low = lt.lower()
        expect("letter-multiparagraph:%d" % li, lt.count("\n\n") >= 8)
        expect("letter-sender-email:%d" % li, PERSONA_EMAIL in lt)
        expect("letter-sender-addr:%d" % li, PERSONA_STREET in lt and PERSONA_PLZ in lt)
        expect("letter-recipient:%d" % li, any(r["contact"] in lt for r in RECIPIENTS.values()))
        expect("letter-personal-anrede:%d" % li,
               any(r["anrede"] in lt for r in RECIPIENTS.values()))
        expect("letter-citydate:%d" % li, PERSONA_CITY in lt)
        expect("letter-betreff:%d" % li, "Bewerbung als" in lt)  # Betreff nennt die Rolle wortgleich
        expect("letter-cv-studium:%d" % li, PERSONA_SCHOOL in lt and PERSONA_GRADE in lt)
        expect("letter-cv-praxis:%d" % li,
               PERSONA_EMPLOYER in lt and "studentische Hilfskraft" in lt)
        expect("letter-cv-tools:%d" % li,
               "FastAPI" in lt and "Streamlit" in lt and "Hugging Face" in lt)
        expect("letter-cv-thesis:%d" % li, PERSONA_THESIS in lt and PERSONA_THESIS_GRADE in lt)
        expect("letter-belegsatz-github:%d" % li, "github.com/" in lt)
        expect("letter-availability:%d" % li, "ab sofort" in low)
        expect("letter-signature:%d" % li, lt.rstrip().endswith(PERSONA_NAME))
    # persona must be FICTIONAL — never the real name/handle/city (privacy). Also assert the
    # whole door payload contains no real identity fragment. The fragments themselves are PII, so
    # they are NOT hardcoded here — this file ships to the PUBLIC showcase repo. They live in a
    # git-ignored denylist in the production repo (job-scout/.showcase-identity-denylist, one fragment per
    # line, '#' comments allowed), outside showcase/ so the publish rsync never copies it. Present
    # in the production repo -> full-strength check; absent on a public checkout / fresh clone / CI -> skipped
    # with a note, exactly like the REAL_DB overlap checks below. To restore full strength in a
    # fresh production-repo clone, recreate that file locally (it is intentionally never committed).
    door_blob = json.dumps(door, ensure_ascii=False).lower()
    _denylist = os.path.join(HERE, "..", "job-scout", ".showcase-identity-denylist")
    _frags = []
    if os.path.exists(_denylist):
        with open(_denylist, encoding="utf-8") as _fh:
            _frags = [ln.strip().lower() for ln in _fh
                      if ln.strip() and not ln.lstrip().startswith("#")]
    if _frags:
        for _i, _real in enumerate(_frags):
            # label carries only an index, never the fragment, so a failure log leaks no PII
            expect("door-no-real-token:%d" % _i, _real not in door_blob)
    else:
        print("  note: identity denylist absent — real-identity-token check skipped (public checkout)")
    door_companies = {norm(j.get("company", "")) for j in jobs.values()}

    # ---- demo applog (Bewerbungsstatus) ------------------------------------------------------
    entries = demo["applog"]["entries"]
    VOCAB = {"wartend", "gespraech", "absage", "zusage", "zurueckgezogen", "bereit"}
    expect("applog>=6", len(entries) >= 6)
    expect("applog-status-vocab", all(x.get("status") in VOCAB for x in entries))
    expect("applog-dates-iso", all(re.match(r"^\d{4}-\d{2}-\d{2}$", x.get("datum", "")) for x in entries))
    expect("applog-has-overdue", any(x["status"] == "wartend" and not x.get("rueckmeldung")
                                     and (days_old(x["datum"]) or 0) >= demo["applog"]["followupDays"]
                                     for x in entries))
    expect("applog-has-gespraech+absage",
           any(x["status"] == "gespraech" for x in entries) and any(x["status"] == "absage" for x in entries))
    seen_names = {norm(e.get("company", "")) for e in seen}
    expect("applog-role-hit-firm", any(norm(x["firma"]) in seen_names for x in entries))

    # seeded marks (so neither badge starts at 0): exactly 3 on open, un-applied Treffer —
    # two „bewerben" (Vorgemerkt in Bewerbungen) and one „merken" (the shortlist tab).
    marks = demo.get("marks") or {}
    expect("has-3-marks", len(marks) == 3)
    expect("marks-2-bewerben-1-merken",
           sorted(m.get("mark") for m in marks.values()) == ["bewerben", "bewerben", "merken"])
    _by_url = {e.get("url"): e for e in seen}
    for _u, _m in marks.items():
        _e = _by_url.get(_u)
        expect("mark-valid:%s" % _u,
               _e is not None and str(_e.get("status", "")).startswith("included")
               and not _e.get("applied") and _m.get("mark") in ("bewerben", "merken"))

    # ---- hosts: everything sits on RFC 2606 reserved domains --------------------------------
    demo_hosts = set()
    for e in seen:
        demo_hosts.add(host_of(e.get("url", "")))
        for u in e.get("supersededUrls", []):
            demo_hosts.add(host_of(u))
    for j in jobs.values():
        demo_hosts.add(host_of(j.get("url", "")))
    for hh in sorted(demo_hosts):
        expect("url-on-example:%s" % hh, on_example(hh))
    gov_hosts = ([p[2:] if p.startswith("*.") else p for p in demo["allowlist"] + demo["neverlist"]]
                 + list(hv.keys())
                 + [x for r in db["_meta"]["runs"] for x in r.get("blockedHosts", [])])
    for hh in sorted(set(gov_hosts)):
        expect("govhost-on-example:%s" % hh, on_example(hh))

    # parity: our vendored norm() must behave exactly like persist_run.norm when importable
    try:
        sys.path.insert(0, os.path.join(HERE, "..", "job-scout"))
        from persist_run import norm as real_norm  # noqa
        samples = ["Nova Semantic GmbH", "AI Engineer (m/w/d)", "KI-Entwickler w/m/d 100% remote", "A|B Corp"]
        expect("norm-parity", all(norm(s) == real_norm(s) for s in samples))
    except Exception:
        print("  note: persist_run not importable — norm parity check skipped (public checkout)")

    # (a)+(b) overlap with the REAL private DB — only when it is present
    if os.path.exists(REAL_DB):
        real = json.load(open(REAL_DB, encoding="utf-8"))
        real_seen = real.get("seen", [])
        real_companies = {norm(e.get("company", "")) for e in real_seen if e.get("company")}
        real_hosts = {host_of(e.get("url", "")) for e in real_seen if e.get("url")}
        real_hosts |= {str(k).lower() for k in (real.get("_meta", {}).get("hostVerdicts") or {})}
        real_hosts.discard("")
        demo_companies = {norm(e.get("company", "")) for e in seen}
        demo_companies |= {norm(x["firma"]) for x in entries}
        demo_companies |= door_companies
        all_demo_hosts = demo_hosts | {hh for hh in (p[2:] if p.startswith("*.") else p
                                       for p in demo["allowlist"] + demo["neverlist"])} | set(hv.keys())
        comp_overlap = demo_companies & real_companies
        host_overlap = all_demo_hosts & real_hosts
        expect("zero-company-overlap", not comp_overlap)
        expect("zero-host-overlap", not host_overlap)
        if comp_overlap:
            print("  COMPANY OVERLAP:", sorted(comp_overlap))
        if host_overlap:
            print("  HOST OVERLAP:", sorted(host_overlap))
        if os.path.exists(REAL_APPLOG):
            ral = json.load(open(REAL_APPLOG, encoding="utf-8"))
            real_firms = {norm(x.get("firma", "")) for x in ral.get("entries", [])}
            lap = demo_companies & real_firms
            expect("zero-applog-firm-overlap", not lap)
            if lap:
                print("  APPLOG FIRM OVERLAP:", sorted(lap))
        print("  overlap checks ran against %d real companies / %d real hosts." % (len(real_companies), len(real_hosts)))
    else:
        print("  note: %s absent — company/host overlap checks skipped (public checkout)." % REAL_DB)

    if fails:
        print("make_demo_data selftest: FAIL -> " + ", ".join(fails))
        return 1
    print("make_demo_data selftest: ALL PASS ✓ (determinism + coverage + overlap-zero)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
