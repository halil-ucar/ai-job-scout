# AI Job Scout

[![ci](https://github.com/halil-ucar/ai-job-scout/actions/workflows/ci.yml/badge.svg)](https://github.com/halil-ucar/ai-job-scout/actions/workflows/ci.yml)

**▶ [Open the demo](https://halil-ucar.github.io/ai-job-scout/)** — no login, no setup.
Click through matches, review queue and archive — all data fictional.

**An autonomous job-discovery pipeline with staged LLM verification — built from
Claude Code workflows (multi-agent orchestration) and deterministic Python.**

The scout searches the web daily for matching positions, verifies every posting in
stages (is the link still alive? do role, location and contract fit?) and maintains a
growing cross-run memory that feeds a dashboard: new matches, the open review queue,
the archive. The point is not "an LLM classifies jobs" — it is the **reliability
architecture** around it: hard code gates instead of prompt instructions, cost
tiering, fail-closed/fail-open chosen per path, and deterministic, self-tested
persistence.

---

## The problem

The interesting job boards are walled against bots: LinkedIn, StepStone, Indeed and
Xing prohibit automated access and actively block it. Web search, in turn, is only a
**sample** — Google's `site:` index varies from run to run; no single search path finds
everything. And naive LLM screening is expensive and produces false positives:

- **Dead links** — a posting that still looks "live" in a search snippet has in
  reality long been closed.
- **Wrong role** — a title keyword alone says nothing about the employer or the
  seniority level.
- **Re-uploaded duplicates** — companies repost the same ad under a new ID; exact
  keys see "new" positions and pay the verification cost twice.

Running an LLM over every raw posting is therefore both **unreliable** and
**expensive**. The scout is, at its core, the answer to both.

---

## Architecture

```mermaid
flowchart TD
    subgraph SRC["Discovery — multiple complementary sources"]
      WS["WebSearch lanes<br/>role-in-title + role-in-body + tool signals (n8n/LLM/RAG)"]
      API["2 free job APIs<br/>arbeitnow · himalayas"]
      WATCH["Employer watchlist — official career feeds<br/>Personio · Ashby · softgarden · Teamtailor/RSS · Greenhouse · Recruitee<br/>grows itself from in-scope finds on audited hosts"]
      MAIL["Gmail alert bridge<br/>Indeed / StepStone / LinkedIn"]
    end
    SRC --> DEDUP["Canonical repost dedup<br/>company+title, fuzzy · URL history"]
    DEDUP --> LIVE{"HARD liveness gate<br/>curl engine · 200 / 404 / 410"}
    LIVE -->|"DEAD / SOFT-DEAD"| DROP["dropped"]
    LIVE -->|"LIVE / AMBIG"| T0["Tier 0 regex prefilter — 0 tokens<br/>confident seniority words · contract type · out-of-field roles<br/>(a bare 'Senior' goes to the years gate)"]
    T0 --> T1["Tier 1 cheap LLM triage<br/>reads only the posting, drops certain non-fits"]
    T1 --> T2["Tier 2 deep check — expensive model<br/>employer research + criteria-injected verify<br/>six-part rubric, summed in code → fitScore 0–100"]
    T2 --> PERSIST["Deterministic persistence<br/>3 synchronous code gates + server-side CI merge gate"]
    PERSIST --> DASH["Dashboard artifact + Google Drive mirror"]
    DASH --> ACT["User action channel<br/>applied / reviewed / discarded — idempotent"]
    ACT -.->|"back into the pipeline"| DEDUP
```

Discovery draws candidates from **complementary signals**: role-in-title and
role-in-body plus tool signals — because many real AI-automation roles never carry
"AI" in the title. The search runs in **two passes** per run (union, deduplicated) and
is extended by deterministic free feeds. The pipeline then runs **once** over the
deduplicated union: hard liveness first (it saves tokens), then the three
verification tiers. Confirmed matches are produced exclusively by the tier-2 deep
check.

---

## Engineering decisions

The central decisions, each as *problem → decision → effect*.

- **Hard code gates instead of prompt rules.**
  *Problem:* "please, no dead links / no excluded employer / no excluded criteria" in
  a prompt does not hold reliably. *Decision:* liveness, criteria and the fit
  threshold are encoded as code conditions in **three synchronized places** (workflow
  verify, persistence writer, post-run gate) — plus a **server-side CI gate** before
  any merge to `main`. *Effect:* a run that skipped the deep check cannot slip
  through as a match anywhere — not even if the session wanted it to.

- **Cost tiering (cheap models filter, the expensive model judges).**
  *Problem:* the expensive model on every posting means exploding cost (one run
  actually spiked to ~200 deep checks). *Decision:* tier 0 (0-token regex) → tier 1
  (cheap model, reads only the posting) → tier 2 (expensive model, employer
  research). Each tier is a **reducer**. *Effect:* the expensive judgement only sees
  the survivors; cost per run is measured and persisted.

- **Asymmetric filters (only a certain signal rejects).**
  *Problem:* an over-strict early filter throws away fitting jobs — false negatives
  cost more than false positives here, since a false positive only costs one later
  check. *Decision:* tiers 0/1 reject **only** on word-boundary-safe hits; every
  doubt is passed upward. *Effect:* "Expert" rejects, "Expertise" does not; "intern"
  is not "international". A bare "Senior" is not rejected by regex at all: a small
  extraction agent returns the minimum years the ad requires plus the verbatim quote,
  and code archives the posting only on more than three years backed by that quote —
  no number, an unreadable ad or an agent failure never rejects. Location and all
  semantic criteria stay entirely with the LLM.

- **Fail-closed vs. fail-open — chosen deliberately per path.**
  *Problem:* "always abort safely" is wrong when a network hiccup would kill a run;
  "always continue" is wrong when the private criteria are missing. *Decision:* the
  private criteria bundle is **fail-closed** (if it is absent, nothing is confirmed
  as a match and the results carry a visible banner); the liveness/sweep side is
  **fail-open** (AMBIG or timeout never closes a living posting). *Effect:* no
  excluded employer ever slips through, and a bot wall never kills a real job.

- **Idempotent at-least-once ingest.**
  *Problem:* the return channel (the user marking items in the dashboard) can arrive
  twice. *Decision:* the ingest is idempotent — an already-applied action is archived
  as done, never re-applied, and can **never** produce an `included` status.
  *Effect:* the return channel cannot corrupt data, no matter how often it runs.

- **Every data mutation goes through tested scripts — the LLM never merges by hand.**
  *Problem:* hand-merged results lose markers or invent "matches". *Decision:*
  persistence, sweeps and action ingest are deterministic scripts with **offline
  selftests** (31 scripts carry `--selftest`, auto-discovered by one runner script).
  *Effect:* the gates can be verified without a model and without a network.

- **Delivery receipt for prompt content (canary).**
  *Problem:* a relay fault can silently mangle the most important prompt ingredient —
  the private criteria — and the run then keeps "judging" criteria-blind.
  *Decision:* every criteria-carrying prompt ends with a deterministic receipt token
  that every verdict must echo back. Without a valid echo, no rejection and no match
  counts; if the criteria bundle is missing entirely, all LLM tiers shut down (fail
  fast) instead of burning tokens. *Effect:* criteria delivery is **proven** per
  check, not hoped for.

- **Adversarial counter-check before every match.**
  *Problem:* even a careful deep check occasionally confirms plausible-but-wrong
  matches — exactly where an error is expensive (an application actually sent).
  *Decision:* every match candidate receives exactly **one** second, independent
  opinion from the expensive model with a mandate to refute; asymmetric — only a
  positively evidenced rule violation refutes. *Effect:* 0–2 extra checks per run add
  a second line of defence at the most expensive point of the pipeline.

- **Secrets and criteria in a runtime env bundle, never in git.**
  *Problem:* the employer blacklist, the exclusion criteria and the personal profile
  must not be on GitHub. *Decision:* they live only in an environment variable
  (base64 JSON); a loader pulls them at runtime. *Effect:* the committed repo
  contains the mechanism, never the data — and so does this public showcase.

- **The fit score is summed in code, not estimated by the model.**
  *Problem:* a holistic 0–100 number from the model hides its weighting, and scores
  from different runs are hard to compare. *Decision:* the model fills six sub-scores,
  each with an evidence line; code sums them. *Effect:* the weighting is fixed in code
  and scores are comparable across runs.

- **Judgement stages are frozen by a test.**
  *Problem:* an innocent-looking edit can change what a judging agent receives, and
  nothing fails. *Decision:* the real workflow script runs offline through a fixture
  scenario with scripted agent answers (0 tokens); every judgement call — prompt hash
  plus model, effort, schema and all call options — is compared with a golden file.
  The same harness runs 224 plumbing checks. *Effect:* an unintended change to a
  judging stage turns the test red before it reaches a run.

- **Every fetched host is audited first.**
  *Problem:* beyond the walled boards named above, any host may forbid automated
  access in its terms. *Decision:* before first use, each host's robots.txt,
  text-and-data-mining reservation and original visitor terms are read and the verdict
  is recorded with the quote; forbidding hosts go on a never-fetch list enforced in
  code in three synchronized, parity-tested places (workflow, liveness engine,
  allowlist checker), behind a deny-by-default network allowlist (about 100 hosts).
  *Effect:* neither scripts nor agents fetch such a host; a find there is only a hint
  that must be re-located on the employer's own page.

- **Measured feedback loops.**
  *Problem:* caps (how many discovery passes?) are otherwise guesswork. *Decision:*
  per run, token spend and the marginal discovery yield per pass are persisted.
  *Effect:* the pass cap is tuned on real data (the curve `api:+137, p1:+95, p2:+44`
  showed that later passes only fish the long tail).

---

## Lessons learned

Real incidents from operation — and the architecture changes they triggered.

- **The 411-agent run.** An under-filled dedup list sent ~150 long-known postings
  through the expensive deep check again. Later, a relay model returned a schema-valid
  but **empty** chunk of the dedup view; the workflow counted it as loaded and
  re-checked decided postings. → No model copies the dedup view (about 1,700 entries)
  or the private criteria any more: a preparation script builds the view in code and a
  generated wrapper hands it to the workflow as **data**.
- **Snippet "liveness" shipped dead links.** An aggregator "match" (LinkedIn class)
  had long closed by the time it was reported. → Liveness became a **hard code
  gate**: only the curl engine (directly or via a specific canonical URL) counts; a
  snippet yields at best `unverified`.
- **Boards rotate posting IDs on re-upload.** One role turned into two matches
  (duplicate deep checks). → **Canonical company+title folding** with URL history:
  the old URL moves to `supersededUrls`; the dossier and the fitScore stay untouched.
- **A redirect nearly defeated a liveness check.** A posting that redirected to the
  careers overview page looked "live" with HTTP 200. → The liveness check marks a
  redirect to a much flatter path as AMBIG instead of LIVE.
- **A relay mangled the criteria — a million-token run went criteria-blind.** A
  tool-call parameter arrived byte-mangled; the run kept verifying without the
  private criteria. → The criteria now travel as **data** (deterministically
  length-validated) instead of through model hands, every prompt carries the delivery
  receipt (canary), and a criteria-less run shuts the LLM tiers down entirely.
- **A usage limit mid-run produced a normal-looking result.** Every further agent
  failed instantly; the script kept launching hundreds and returned a result full of
  failure placeholders. → Every agent launch goes through one **guard** that aborts on
  a limit signature or on consecutive failures and returns an explicit "aborted" result
  the persistence writer refuses; a content-addressed checkpoint (key = hash of the
  exact prompt) lets a restarted run reuse every finished agent result byte for byte.
  Deliberately no cap on deep checks — the guard reacts to failures, not to volume.
- **A non-existent model id did not fail.** Another model silently served the call.
  → After every run a script compares, per agent, the pinned model with the model that
  actually answered (from the transcripts); the run record carries the result.

---

## Numbers

*Verified from the production repo, as of 2026-12-01:*

| Metric | Value |
|---|---|
| Tracked postings (cross-run memory) | ~1,700 |
| Runs in memory | 110 (80 of them full pipeline runs) |
| Scripts with an offline `--selftest` | 31 |
| Offline plumbing checks | 224 + the judgement freeze test |
| Discovery sources | WebSearch lanes (2 signals, 2 passes per run) · 2 free APIs (arbeitnow, himalayas) · employer watchlist feeds (Personio, Ashby, softgarden, Teamtailor/RSS, Greenhouse, Recruitee) · Gmail alert bridge |
| Verification stages per posting | liveness gate + tiers 0/1/2 + adversarial counter-check (+ the years gate for Senior titles) |
| Fit scale | fitScore 0–100, six-part rubric summed in code (match threshold 50) |

(The numbers grow with every daily run.)

---

## Stack

- **Python 3** (stdlib-first) — prefilter, persistence writer, sweeps, action
  ingest, API/mail fetchers, all with offline selftests.
- **Multi-agent LLM orchestration** — Claude Code workflow (JS): deterministic
  fan-out across discovery lanes and verification tiers, every model and effort
  level pinned explicitly.
- **Bash / curl** — the 0-token liveness engine.
- **GitHub Actions** — auto-merge of data to `main` only when the diff is confined
  to the data files, behind a server-side deep-check gate; UI smoke tests for
  dashboard changes; the deployments. The code selftests run locally before every
  code merge (the automatic code-CI trigger is currently switched off).
- **Google Drive API + Apps Script** — live data layer for the dashboard, the Gmail
  bridge, and the return channel for user actions.
- **GitHub Pages + Apps Script ("the door")** — a cookie-less one-click path from
  the phone: a public generic GUI
  ([`jobscout-door`](https://github.com/halil-ucar/jobscout-door)) talks
  token-checked to an Apps Script endpoint and writes actions into the Drive return
  channel — deliberately built as a replaceable layer.
- **fpdf2** — deterministic one-page PDF output.

---

## Demo

**▶ [Open the demo](https://halil-ucar.github.io/ai-job-scout/)** — no login, no setup.

The demo is the dashboard UI, fed by a deterministic generator of synthetic
data (`make_demo_data.py`) — every company invented, every URL on RFC 2606 domains
(`example.com`/`.org`), asserted **overlap-free** against the real database. CI
re-runs the generator and checks that the committed data and the published page carry
exactly its output, so what the demo shows is reproducible from this repository. A
banner marks everything as demo throughout. The demo UI is in German — that is the
product's actual audience.

*No login needed, works offline too: download
[`docs/index.html`](docs/index.html) and open it with a double click (fully
self-contained, loads nothing).*

![AI Job Scout — overview (demo)](img/demo-uebersicht.png)

![AI Job Scout — review queue (demo)](img/demo-pruefen.png)

![AI Job Scout — an opened deep-check panel: the evidence behind a verdict (demo)](img/demo-deepcheck.png)

---

## Why is the production repo private?

The production repo's git history is the real job search — tracked postings with
their dossiers, applied-to companies, and references to the private exclusion
criteria. What belongs in public is the **design** and the **decisions**, not the
personal data. This showcase is therefore its own fresh repo; the private search
strategies (query lists) and all personal data stay out.

---

## Roadmap

- **Remove the "door" layer once it becomes redundant.** The one-click path from the
  phone currently runs through a GitHub Pages GUI + Google Apps Script (a door and a
  mailbox in front of the automation engine). As soon as the surrounding tooling
  covers this path natively, the layer goes away — less infrastructure and lower
  latency per click. The detour is built as a replaceable layer, not as a
  foundation. (A Cloudflare worker mentioned here earlier was never deployed — the
  door replaced it before it went live.)
- **Search-funnel tuning as a standing, data-driven cycle.** A deterministic
  evaluator periodically reads the persisted run metrics (yield per discovery lane
  and pass, tokens per confirmed match); changes to the search run as time-boxed
  experiments against a measured baseline and end automatically when they do not
  prove out.

---

## Repository contents

```
README.md            — this document
onepager.md          — one-page summary (source of the PDF hand-out)
onepager_build.py    — builds the one-page PDF (fpdf2; needs the production repo's
                       vendored font, so it does not build from this checkout)
make_demo_data.py    — deterministic synthetic-data generator (+ --selftest)
build_demo.py        — bakes the demo data into the dashboard UI (the UI template
                       lives in the production repo)
demo-seen.json       — the invented demo data (committed because synthetic)
docs/index.html      — the built demo (self-contained; served via GitHub Pages)
scripts/             — CI check: the artifact carries exactly the committed demo data
excerpts/            — curated, criteria-free file excerpts from the production repo
img/                 — demo screenshots
.github/workflows/   — showcase CI: selftest, data reproducibility, syntax checks
LICENSE              — MIT
```

The excerpts (the liveness engine, the tier-0 prefilter, the criteria loader, the
persistence gate block, a full selftest) contain **no** private criteria and no real
company names — they show the mechanics, not the data. Each excerpt's header names the
production snapshot it was taken from.
