#!/usr/bin/env python3
"""onepager_build.py — render onepager.md to a STRICTLY one-page A4 PDF (fpdf2 + vendored Lato).

An attachment for portals that only accept files. It is a PROJECT one-pager: it carries NO
personal name / contact / salary (the application e-mail itself carries the identity). onepager.md
is the single committed source; this script parses its light markdown (# title, ## section,
- bullet, plain paragraph) and lays it out with the Lato fonts vendored in ../job-scout/fonts.

Like the letter flow it VERIFIES the artifact: exactly one page (else it names the shortening
order and fails). The PDF goes to a path you pass (default: the scratchpad) and is delivered in
chat — PDFs are NEVER committed.

Usage:
    python3 showcase/onepager_build.py --out /path/onepager.pdf
    python3 showcase/onepager_build.py --selftest
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "onepager.md")
FONT_DIR = os.path.join(HERE, "..", "job-scout", "fonts")

# Lato is a text font without arrow glyphs; map the few risky codepoints to safe equivalents.
_SANITIZE = {"→": "->", "‑": "-", "–": "–", "—": "—"}


def _ensure_deps():
    # Catch BaseException, not just Exception: fpdf2 imports the system `cryptography`,
    # whose broken native binding on a fresh container raises a pyo3 PanicException
    # (missing _cffi_backend) that is NOT an Exception. Installing the cffi wheel
    # repairs the binding (same self-heal as gdrive_sync.py).
    try:
        import fpdf  # noqa: F401
    except BaseException:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet",
                        "cffi", "fpdf2"], check=True)


def sanitize(s):
    for k, v in _SANITIZE.items():
        s = s.replace(k, v)
    return s


def parse_md(text):
    """Return an ordered list of blocks: ('title',s) ('pitch',s) ('h2',s) ('p',s) ('ul',[items])."""
    blocks = []
    bullets = []
    seen_title = False

    def flush_bullets():
        if bullets:
            blocks.append(("ul", bullets[:]))
            bullets.clear()

    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush_bullets()
            continue
        if line.startswith("# "):
            flush_bullets()
            blocks.append(("title", line[2:].strip()))
            seen_title = True
        elif line.startswith("## "):
            flush_bullets()
            blocks.append(("h2", line[3:].strip()))
        elif line.startswith("- "):
            bullets.append(line[2:].strip())
        else:
            flush_bullets()
            # the first plain paragraph right after the title is the pitch
            kind = "pitch" if (seen_title and not any(b[0] in ("h2", "p", "ul") for b in blocks)) else "p"
            blocks.append((kind, line.strip()))
    flush_bullets()
    return blocks


def build_pdf(md_text, out_path):
    """Render and verify. Returns list of problems (empty = OK, PDF written)."""
    _ensure_deps()
    from fpdf import FPDF

    reg = os.path.join(FONT_DIR, "Lato-Regular.ttf")
    bold = os.path.join(FONT_DIR, "Lato-Bold.ttf")
    for f in (reg, bold):
        if not os.path.exists(f):
            return ["font file missing: %s (vendored Lato required)" % f]

    LEFT, RIGHT, TOP, BOTTOM = 18.0, 16.0, 14.0, 14.0
    pdf = FPDF(format="A4", unit="mm")
    pdf.set_margins(LEFT, TOP, RIGHT)
    pdf.set_auto_page_break(True, margin=BOTTOM)
    pdf.add_font("Lato", "", reg)
    pdf.add_font("Lato", "B", bold)
    pdf.add_page()
    usable_w = 210.0 - LEFT - RIGHT

    def block(txt, size, style, lh, gap_before=0.0, indent=0.0, bullet=False):
        if gap_before:
            pdf.ln(gap_before)
        pdf.set_font("Lato", style, size)
        pdf.set_x(LEFT + indent)
        prefix = "•  " if bullet else ""
        pdf.multi_cell(usable_w - indent, lh, sanitize(prefix + txt), new_x="LMARGIN", new_y="NEXT")

    for kind, val in parse_md(md_text):
        if kind == "title":
            block(val, 20, "B", 8.4)
        elif kind == "pitch":
            block(val, 10, "", 4.7, gap_before=1.2)
        elif kind == "h2":
            block(val, 11.5, "B", 5.2, gap_before=2.6)
        elif kind == "p":
            block(val, 9.3, "", 4.4, gap_before=1.0)
        elif kind == "ul":
            for i, item in enumerate(val):
                block(item, 9.3, "", 4.4, gap_before=(1.0 if i == 0 else 0.4), indent=2.0, bullet=True)

    problems = []
    if pdf.page_no() != 1:
        problems.append("PDF hat %d Seiten statt 1 — kürzen in dieser Reihenfolge: erst die "
                        "Architektur-Liste straffen, dann eine Kernentscheidung zusammenfassen, "
                        "NIEMALS Titel/Pitch/Links entfernen." % pdf.page_no())
        return problems
    pdf.output(out_path)
    return problems


def main():
    if "--selftest" in sys.argv:
        return selftest()

    def arg(name, default=None):
        if name in sys.argv:
            i = sys.argv.index(name)
            return sys.argv[i + 1] if i + 1 < len(sys.argv) else default
        return default

    out_path = arg("--out")
    if not out_path:
        print("usage: onepager_build.py --out <out.pdf> | --selftest")
        return 2
    if not os.path.exists(SRC):
        print("onepager_build: source %s not found." % SRC)
        return 2
    md = open(SRC, encoding="utf-8").read()
    problems = build_pdf(md, out_path)
    if problems:
        print("onepager_build: FAIL —")
        for p in problems:
            print("  - " + p)
        return 1
    print("onepager_build: OK — %s (1 Seite, Lato eingebettet)." % out_path)
    return 0


def selftest():
    import tempfile
    fails = []
    md = open(SRC, encoding="utf-8").read() if os.path.exists(SRC) else "# T\nPitch.\n## S\n- a\n- b\n"
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "t.pdf")
        probs = build_pdf(md, out)
        if probs:
            fails.append("build: " + "; ".join(probs))
        elif not os.path.exists(out) or os.path.getsize(out) < 3000:
            fails.append("pdf-too-small-or-missing")
        # overflow must be DETECTED (not silently clipped): blow the content far past one page
        big = md + ("\n\n## Überlauf\n" + "\n".join("- Sehr viel zusätzlicher Text " * 3 for _ in range(120)))
        out2 = os.path.join(td, "t2.pdf")
        probs2 = build_pdf(big, out2)
        if not any("Seiten statt 1" in p for p in probs2):
            fails.append("overflow-not-detected")
        if os.path.exists(out2):
            fails.append("overflow-should-not-write-pdf")
    if fails:
        print("onepager_build selftest: FAIL -> " + ", ".join(fails))
        return 1
    print("onepager_build selftest: ALL PASS ✓ (1-Seiten-Check + Überlauf-Erkennung)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
