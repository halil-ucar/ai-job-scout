#!/usr/bin/env python3
# Excerpt from the private production repo (as of 2026-07) — for illustration only.
"""apply_user_actions.py — deterministic ingest of the user's dashboard actions.

The dashboard has a "Prüfliste" drawer where the user clicks marks onto open
UNVERIFIED postings (geprüft / beworben / verworfen) and exports them as an
actions JSON. That JSON travels back here — via the Google Drive return channel
(job-scout/user-actions.json, pulled by `gdrive_sync.py --pull-actions`) or
pasted into a session and saved to a file — and THIS script applies it to
ai-job-search-seen.json with the same deterministic discipline as persist_run.py.

This is the generic ACTION CHANNEL that the later application tracker (and the
cover-letter generation) will reuse: one schema, one ingest point, an extensible
action vocabulary. v1 vocabulary:

    checked    "geprüft/erledigt"  unverified* -> closed-user-checked
    dismissed  "verworfen"          unverified* or included* -> closed-user-dismissed
    applied    "beworben"           sets applied=<date> on unverified*/included*;
                                    additionally unverified* -> closed-user-applied
                                    (an included match stays a match — the applied
                                    date is tracker groundwork, shown as a badge)

The channel is AT-LEAST-ONCE (a Drive push can fail, an export can be pasted
twice), so the ingest is IDEMPOTENT: an action whose entry is already in the
target state is archived as done (result "already-done"), never re-rejected and
never allowed to damage recorded data.

HARD limits (mirror the routine's gates):
  * an action can NEVER create or upgrade to an "included*" status — the dossier/
    deep-check pipeline stays the only source of confirmed matches;
  * unknown action verbs / unmatched ids are NOT applied; they stay in the file
    under "actions" with an _error note, so a newer script version (or a human)
    can pick them up — nothing is silently discarded.

Actions file format ({} or a bare list of actions):
    { "actions":   [ {"id": "<url or company|title>", "action": "checked",
                      "date": "2026-07-03", "note": "optional"} , ... ],
      "processed": [ ...already-applied actions (archive, appended here)... ] }

Usage:
    python3 job-scout/apply_user_actions.py --run <run-id> [--actions <path>] [--dry-run]
    python3 job-scout/apply_user_actions.py --selftest
Safe NO-OP (exit 0) when the actions file is missing or has no pending actions.
Run it at the START of a routine run (after --pull-actions, before the workflow),
with the run's id, so the flips appear under the current run in the dashboard.
In the PASTE flow (no routine run afterwards), finish with
`python3 job-scout/gdrive_sync.py --push-actions` so the archive survives the
ephemeral container.
"""
import json
import os
import sys

# Shared identity/serialization helpers — persist_run.py is the single source of
# truth for how entries are keyed (norm/company+title, url minus query) and how
# statuses map to dashboard families. Importing (same directory, on sys.path when
# run as a script) prevents silent divergence between the DB writers.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from persist_run import norm as _norm, _url_key, family  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "ai-job-search-seen.json")
ACTIONS = os.path.join(HERE, "user-actions.json")

# Verb schema: `on` = status prefixes the action is VALID on; `flip_on` = the subset
# whose status actually changes to `new` (defaults to `on`); `stamp` = field written
# with the action date on every valid target.
RULES = {
    "checked":   {"on": ("unverified",),             "new": "closed-user-checked"},
    "dismissed": {"on": ("unverified", "included"),  "new": "closed-user-dismissed"},
    "applied":   {"on": ("unverified", "included"),  "new": "closed-user-applied",
                  "flip_on": ("unverified",), "stamp": "applied"},
    # cover-letter request from the dashboard (2026-07-03): stamp-only, NEVER a status
    # change — the letter itself is produced in an interactive session (letter_build.py).
    "letter":    {"on": ("unverified", "included"),  "new": "",
                  "flip_on": (), "stamp": "letterRequested"},
}


def find_entry(db, action_id):
    """Match an action id against the seen list: by url (via persist_run._url_key — since
    2026-07-06 FUNCTIONAL query params are part of the identity, only tracking params like
    utm_* are stripped) or by 'company|title'. The company|title form is compared via a
    normalization of the WHOLE id string, so a '|' inside a company or title cannot break it."""
    aid = (action_id or "").strip()
    if not aid:
        return None
    uk = _url_key(aid)
    for e in db.get("seen", []):
        if e.get("url") and _url_key(e["url"]) == uk:
            return e
    # a repost refresh may have moved the id's url into the entry's link history
    for e in db.get("seen", []):
        if any(u and _url_key(u) == uk for u in (e.get("supersededUrls") or [])):
            return e
    if "|" in aid:
        target = _norm(aid)  # norm() folds '|' into whitespace on both sides
        for e in db.get("seen", []):
            if _norm((e.get("company") or "") + " " + (e.get("title") or "")) == target:
                return e
    return None


def apply_actions(db, actions, run):
    """Pure core. Returns (applied, rejected) and mutates db entries.
    `applied` includes idempotent replays (result 'already-done'); `rejected` actions
    carry an _error field explaining why (kept pending, never discarded)."""
    applied, rejected = [], []
    for a in actions or []:
        if not isinstance(a, dict):
            continue
        verb = str(a.get("action") or "").strip().lower()
        rule = RULES.get(verb)
        if rule is None:
            rejected.append({**a, "_error": "unknown action %r (this script knows: %s)"
                             % (verb, "/".join(sorted(RULES)))})
            continue
        e = find_entry(db, a.get("id"))
        if e is None:
            rejected.append({**a, "_error": "no seen entry matches id"})
            continue
        status = str(e.get("status") or "").lower()
        flip_on = rule.get("flip_on", rule["on"])
        valid_target = any(status.startswith(p) for p in rule["on"])
        would_flip = any(status.startswith(p) for p in flip_on)

        # IDEMPOTENT replay: entry already in the target state -> archive, touch nothing.
        # Covers (a) a flipped entry (status/userAction match), and (b) a stamp-only verb on
        # a non-flip target that is already stamped (e.g. "applied" replayed on a match).
        stamp_done = (not rule.get("stamp")) or bool(e.get(rule["stamp"]))
        already = ((e.get("userAction") == verb or status == rule["new"]) and stamp_done) or \
                  (rule.get("stamp") and stamp_done and valid_target and not would_flip)
        if already:
            applied.append({**a, "processedRun": run, "result": "already-done"})
            continue

        if not valid_target:
            rejected.append({**a, "_error": "%s only valid on %s* (status=%s)"
                             % (verb, "/".join(rule["on"]), e.get("status"))})
            continue

        # VALIDATED — now (and only now) write.
        if rule.get("stamp"):
            e[rule["stamp"]] = a.get("date") or ""
        if would_flip:
            e["userAction"] = verb
            e["status"] = rule["new"]
            e["lastChanged"] = run
        if a.get("note"):
            note = (e.get("note") or "").rstrip()
            e["note"] = ((note + " ") if note else "") + "[Du, %s] %s" % (run, a["note"])
        applied.append({**a, "processedRun": run})
    return applied, rejected


def touch_run_record(db, run):
    """Ensure _meta.runs has a record for `run` with fresh counts (paste flow has no
    persist_run.py afterwards to create it). NEVER bumps _meta.lastRun — a user-action
    record carries no engine marker and must not become the gate's target run. In the
    routine flow persist_run.py later overwrites this record with the full one."""
    counts = {"match": 0, "unverified": 0, "closed": 0, "excluded": 0}
    for e in db.get("seen", []):
        if e.get("lastChanged") == run:
            counts[family(e.get("status"))] += 1
    meta = db.setdefault("_meta", {})
    runs = meta.setdefault("runs", [])
    existing = next((r for r in runs if r and r.get("id") == run), None)
    if existing is None:
        runs.append({"id": run, "date": run.split("#")[0],
                     "label": "User-Aktionen (Prüfliste)", "note": "", "counts": counts})
    else:
        existing["counts"] = counts


def load_actions_file(path):
    raw = json.load(open(path, encoding="utf-8"))
    if isinstance(raw, list):
        raw = {"actions": raw}
    if not isinstance(raw, dict):
        raise ValueError("actions file must be an object or a list")
    raw.setdefault("actions", [])
    raw.setdefault("processed", [])
    return raw


def main():
    if "--selftest" in sys.argv:
        return selftest()

    def arg(name, default=None):
        if name in sys.argv:
            i = sys.argv.index(name)
            return sys.argv[i + 1] if i + 1 < len(sys.argv) else default
        return default

    run = arg("--run")
    if not run:
        print("usage: apply_user_actions.py --run <run-id> [--actions <path>] [--dry-run]")
        return 2
    actions_path = arg("--actions", ACTIONS)
    if not os.path.exists(actions_path):
        print("apply_user_actions: %s not found -> no-op." % os.path.basename(actions_path))
        return 0
    try:
        doc = load_actions_file(actions_path)
    except Exception as e:
        print("apply_user_actions: WARNING - cannot parse %s (%s) -> no-op (file left untouched)."
              % (actions_path, e))
        return 0
    if not doc["actions"]:
        print("apply_user_actions: no pending actions -> no-op.")
        return 0

    raw = open(DB, encoding="utf-8").read()
    trailing_nl = raw.endswith("\n")
    db = json.loads(raw)
    applied, rejected = apply_actions(db, doc["actions"], run)

    if "--dry-run" in sys.argv:
        for a in applied:
            print("  would apply: %s -> %s%s" % (a.get("id"), a.get("action"),
                                                 " (already-done)" if a.get("result") else ""))
        for a in rejected:
            print("  would keep pending: %s (%s)" % (a.get("id"), a.get("_error")))
        print("apply_user_actions: DRY-RUN — %d would apply, %d kept pending." % (len(applied), len(rejected)))
        return 0

    if applied:
        touch_run_record(db, run)
        text = json.dumps(db, ensure_ascii=False, indent=2)
        if trailing_nl:
            text += "\n"
        open(DB, "w", encoding="utf-8").write(text)
    # archive processed actions; keep rejected ones pending (with the error note)
    doc["processed"] = (doc.get("processed") or []) + applied
    doc["actions"] = rejected
    json.dump(doc, open(actions_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    for a in applied:
        print("  applied: %s -> %s%s" % (a.get("id"), a.get("action"),
                                         " (already-done)" if a.get("result") else ""))
    for a in rejected:
        print("  kept pending: %s (%s)" % (a.get("id"), a.get("_error")))
    print("apply_user_actions: PASS — %d applied, %d kept pending. (%s updated)"
          % (len(applied), len(rejected), os.path.basename(actions_path)))
    return 0


def selftest():
    fails = []

    def expect(name, cond):
        if not cond:
            fails.append(name)

    # utm_source is a TRACKING param -> stripped for identity; a functional ?id=... would be kept
    # (see persist_run._url_key, contract since 2026-07-06).
    U1 = {"url": "https://x.test/u1?utm_source=alert", "company": "Ufirm", "title": "AI Engineer (m/w/d)",
          "status": "unverified-needs-manual-check", "note": "alt"}
    U2 = {"url": "https://x.test/u2", "company": "Vfirm", "title": "KI Berater", "status": "unverified-CRITERIA-MISSING"}
    U3 = {"url": "", "company": "Pipe|Corp", "title": "AI Dev | Remote", "status": "unverified-needs-manual-check"}
    M1 = {"url": "https://x.test/m1", "company": "Mfirm", "title": "AI Dev", "status": "included",
          "dossier": "## Stelle: ...", "fitScore": 82}
    X1 = {"url": "https://x.test/x1", "company": "Xfirm", "title": "Sr", "status": "excluded-seniority"}
    db = {"_meta": {"lastRun": "OLD", "runs": []},
          "seen": [dict(U1), dict(U2), dict(U3), dict(M1), dict(X1)]}

    acts = [
        {"id": "https://x.test/u1", "action": "checked", "date": "2026-07-03", "note": "passt nicht"},
        {"id": "Vfirm|KI Berater", "action": "applied", "date": "2026-07-03"},   # match by company|title
        {"id": "Pipe|Corp|AI Dev | Remote", "action": "checked"},                # '|' inside company AND title
        {"id": "https://x.test/m1", "action": "applied", "date": "2026-07-03"},  # match stays included
        {"id": "https://x.test/x1", "action": "checked"},                        # excluded -> rejected
        {"id": "https://nope.test/", "action": "checked"},                       # unmatched id -> rejected
        {"id": "https://x.test/u2", "action": "promote-to-match"},               # unknown verb -> rejected
    ]
    applied, rejected = apply_actions(db, acts, "R1")
    expect("applied-4", len(applied) == 4)
    expect("rejected-3", len(rejected) == 3)
    e1 = next(e for e in db["seen"] if e["company"] == "Ufirm")
    expect("checked-flips", e1["status"] == "closed-user-checked")
    expect("checked-lastChanged", e1["lastChanged"] == "R1")
    expect("checked-note", "[Du, R1] passt nicht" in e1["note"] and e1["note"].startswith("alt "))
    e2 = next(e for e in db["seen"] if e["company"] == "Vfirm")
    expect("applied-flips-unverified", e2["status"] == "closed-user-applied" and e2["applied"] == "2026-07-03")
    e3 = next(e for e in db["seen"] if e["company"] == "Pipe|Corp")
    expect("pipe-in-name-matches", e3["status"] == "closed-user-checked")
    e4 = next(e for e in db["seen"] if e["company"] == "Mfirm")
    expect("applied-keeps-match", e4["status"] == "included" and e4["applied"] == "2026-07-03")
    expect("match-never-flipped-down", "lastChanged" not in e4)
    # letter verb: stamp only, no status change; replay -> already-done; excluded rejected
    a2, r2 = apply_actions(db, [{"id": "https://x.test/m1", "action": "letter", "date": "2026-07-04"}], "R1")
    expect("letter-stamps", db["seen"][3]["letterRequested"] == "2026-07-04" and db["seen"][3]["status"] == "included")
    a3, _ = apply_actions(db, [{"id": "https://x.test/m1", "action": "letter", "date": "2026-07-04"}], "R1")
    expect("letter-replay-done", a3 and a3[0].get("result") == "already-done")
    _, r4 = apply_actions(db, [{"id": "https://x.test/x1", "action": "letter"}], "R1")
    expect("letter-excluded-rejected", r4 and "_error" in r4[0])
    e5 = next(e for e in db["seen"] if e["company"] == "Xfirm")
    expect("excluded-untouched", e5["status"] == "excluded-seniority")
    expect("errors-explained", all(a.get("_error") for a in rejected))

    # an action can NEVER mint an included* status
    expect("no-included-minted",
           sum(1 for e in db["seen"] if str(e["status"]).startswith("included")) == 1)

    # IDEMPOTENT replay: same actions again -> archived as already-done, data untouched
    replay, rerej = apply_actions(db, [
        {"id": "https://x.test/u1", "action": "checked", "date": "2026-07-03"},
        {"id": "Vfirm|KI Berater", "action": "applied", "date": "2026-07-03"},
        {"id": "https://x.test/m1", "action": "applied", "date": "2026-07-03"},
    ], "R2")
    expect("replay-all-archived", len(replay) == 3 and all(a.get("result") == "already-done" for a in replay))
    expect("replay-nothing-rejected", rerej == [])
    expect("replay-keeps-applied-date", e2["applied"] == "2026-07-03" and e4["applied"] == "2026-07-03")
    expect("replay-keeps-lastChanged", e1["lastChanged"] == "R1" and e2["lastChanged"] == "R1")

    # run record: created with counts, lastRun NOT bumped (gate safety)
    touch_run_record(db, "R1")
    rec = next(r for r in db["_meta"]["runs"] if r["id"] == "R1")
    expect("runrec-counts", rec["counts"] == {"match": 0, "unverified": 0, "closed": 3, "excluded": 0})
    expect("lastRun-untouched", db["_meta"]["lastRun"] == "OLD")

    # bare-list file format tolerated
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump([{"id": "a", "action": "checked"}], f)
        p = f.name
    doc = load_actions_file(p)
    os.unlink(p)
    expect("bare-list-ok", doc["actions"] and doc["processed"] == [])

    if fails:
        print("apply_user_actions selftest: FAIL -> " + ", ".join(fails))
        return 1
    print("apply_user_actions selftest: ALL PASS ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
