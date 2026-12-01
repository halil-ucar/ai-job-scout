# AI Job Scout

An autonomous job-discovery pipeline with staged LLM verification — built from Claude Code workflows (multi-agent orchestration) and deterministic Python. It finds matching positions, verifies every posting in stages, and maintains a self-tested cross-run memory that feeds a dashboard.

## Problem
The relevant job boards are walled against bots, web search only yields samples, and naive LLM screening is expensive and produces false positives: dead links, wrong roles, re-uploaded duplicates. What is needed is not "an LLM classifies jobs" but the reliability architecture around it.

## Architecture
- Discovery from complementary signals (role-in-title + role-in-body + tool signals), searched in two passes per run, plus two free job APIs, official employer career feeds and a Gmail alert bridge.
- Canonical repost dedup folds cross-board re-uploads (company+title, URL history).
- Hard liveness gate (curl engine) first — it saves tokens, and a search snippet never counts as evidence.
- Three escalating verification tiers: tier-0 regex (0 tokens) → tier-1 cheap LLM triage → tier-2 deep check (employer research + criteria-injected verify, fitScore 0–100).
- Deterministic persistence with synchronous code gates and a server-side CI merge gate; dashboard + Drive mirror; an idempotent user-action channel back into the pipeline.

## Five core decisions
- Hard code gates instead of prompt rules: liveness, criteria and the fit threshold in three synchronized places plus CI — a skipped deep check can never slip through as a match.
- Cost tiering: cheap models filter, the expensive model judges only the survivors; cost per run is measured.
- Asymmetric filters: only a word-boundary-safe signal rejects, every doubt is passed upward — no fitting job is discarded early.
- Fail-closed vs. fail-open, chosen per path: if the private criteria are missing, nothing is confirmed (visible banner); a bot wall or timeout, in turn, never kills a living posting.
- Proven criteria delivery + counter-check: every criteria-carrying prompt ends with a receipt token (no valid echo → no verdict), and every match candidate gets one adversarial second opinion from the expensive model.

## Numbers
~1,700 tracked postings across 110 runs, 31 scripts with an offline selftest, discovery from WebSearch lanes + 2 free APIs + employer watchlist + Gmail bridge (as of 2026-12).

## Stack
Python 3 (stdlib-first) · Claude Code workflow (multi-agent JS) · Bash/curl · GitHub Actions · Google Drive API + Apps Script · GitHub Pages + Apps Script (the "door", a one-click path from the phone) · fpdf2.

## Links
Showcase repo: https://github.com/halil-ucar/ai-job-scout
Demo (dashboard, all data fictional): https://halil-ucar.github.io/ai-job-scout/
