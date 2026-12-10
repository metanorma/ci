#!/usr/bin/env python3
"""Two-engine HTML parity gate (ci#507, epic metanorma/metanorma#692).

Compare the HTML that the legacy (isodoc) engine and the document engine
produced for one flavor, per file, and write a per-flavor sign-off artifact.
Rendering is not done here: callers render both folders first (see
.github/workflows/html-parity.yml).

Usage:
  html_parity.py FLAVOR --isodoc-dir DIR --document-dir DIR [--mode content|markup] [--out-dir DIR]

The ci#504 harness (render-baseline.yml) hashes raw bytes and has no HTML
normalization; the normalization here (normalize_html) is the single
implementation to share with it once its canonicalizers land.
"""
import argparse, difflib, hashlib, html, json, os, re, sys
from datetime import datetime, timezone
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import html_content

_TS = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?")
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class _Norm(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.pre = [], 0

    def _vol(self, s):
        return _UUID.sub("UUID", _TS.sub("TIMESTAMP", s))

    def handle_starttag(self, tag, attrs):
        parts = []
        for k, v in sorted(attrs):
            v = self._vol(v or "")
            if k == "class":
                v = " ".join(sorted(v.split()))
            parts.append(f'{k}="{html.escape(v, quote=True)}"')
        self.lines.append(f"<{tag}{' ' if parts else ''}{' '.join(parts)}>")
        if tag in ("pre", "textarea"):
            self.pre += 1

    def handle_endtag(self, tag):
        self.lines.append(f"</{tag}>")
        if tag in ("pre", "textarea") and self.pre:
            self.pre -= 1

    def handle_data(self, data):
        # Keep one leading/trailing space: "a <b>b</b>" and "a<b>b</b>" differ.
        text = data if self.pre else re.sub(r"\s+", " ", data)
        if text.strip():
            self.lines.append(html.escape(self._vol(text), quote=False))

    # comments, doctype, PIs are dropped deliberately


def normalize_html(html):
    """Canonical one-token-per-line form: comments dropped, whitespace
    collapsed (except in pre), attributes and class tokens sorted, timestamps
    and UUIDs masked."""
    p = _Norm()
    p.feed(html)
    p.close()
    return "\n".join(p.lines) + "\n"


def _files(d):
    return {os.path.relpath(os.path.join(r, f), d): os.path.join(r, f)
            for r, _, fs in os.walk(d) for f in fs if f.lower().endswith((".html", ".htm"))}


def _read(p):
    with open(p, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def diff_dirs(isodoc_dir, document_dir, max_diff_lines=40):
    a, b = _files(isodoc_dir), _files(document_dir)
    res = []
    for rel in sorted(set(a) | set(b)):
        na = normalize_html(_read(a[rel])) if rel in a else None
        if rel not in b:
            res.append({"path": rel, "status": "only-isodoc"})
        elif rel not in a:
            res.append({"path": rel, "status": "only-document"})
        else:
            nb = normalize_html(_read(b[rel]))
            if na == nb:
                res.append({"path": rel, "status": "identical",
                            "sha256": hashlib.sha256(na.encode()).hexdigest()})
            else:
                d = list(difflib.unified_diff(na.splitlines(), nb.splitlines(),
                                              "isodoc", "document", lineterm="", n=1))
                res.append({"path": rel, "status": "differs", "diff_lines": len(d),
                            "diff": d[:max_diff_lines]})
        if na is not None and not na.strip():
            res[-1]["legacy_empty"] = True
    return res


def diff_dirs_content(isodoc_dir, document_dir, skip_classes=html_content.DEFAULT_SKIP_CLASSES,
                      skip_ids=html_content.DEFAULT_SKIP_IDS):
    """Content-parity per file pair (see html_content.py): isodoc is the legacy
    side, so a block present there and absent from document counts as missing."""
    a, b = _files(isodoc_dir), _files(document_dir)
    res = []
    for rel in sorted(set(a) | set(b)):
        if rel not in b:
            res.append({"path": rel, "status": "only-isodoc",
                        "missing": len(html_content.extract_blocks(_read(a[rel]), skip_classes, skip_ids)),
                        "legacy_blocks": len(html_content.extract_blocks(_read(a[rel]), skip_classes, skip_ids))})
        elif rel not in a:
            res.append({"path": rel, "status": "only-document"})
        else:
            r = html_content.compare_blocks(html_content.extract_blocks(_read(a[rel]), skip_classes, skip_ids),
                                            html_content.extract_blocks(_read(b[rel]), skip_classes, skip_ids))
            res.append({"path": rel, "status": "content-missing" if r["missing"] else "content-ok", **r})
    return res


def conclusion(files):
    if not files:
        return "no-html"
    if all(f["status"] == "only-document" or f.get("legacy_empty", False) for f in files):
        return "no-baseline"
    return "parity" if all(f["status"] == "identical" for f in files) else "divergent"


def signoff_path(flavor, out_dir, mode):
    return os.path.join(out_dir, f"{flavor}.json" if mode == "markup" else f"{flavor}.content.json")


def write_signoff(flavor, files, out_dir, mode="markup", max_missing=0):
    os.makedirs(out_dir, exist_ok=True)
    counts = {}
    for f in files:
        counts[f["status"]] = counts.get(f["status"], 0) + 1
    doc = {"flavor": flavor, "engines": ["isodoc", "document"], "conclusion": conclusion(files),
           "counts": counts, "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "files": files}
    if mode == "content":
        totals = {k: sum(f.get(k, 0) for f in files)
                  for k in ("legacy_blocks", "matched", "missing", "accepted", "extra", "retyped",
                            "out_of_order")}
        doc.update(mode="content", max_missing=max_missing, totals=totals,
                   conclusion=html_content.content_conclusion(files, max_missing))
    jp = signoff_path(flavor, out_dir, mode)
    with open(jp, "w") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    return doc, jp


EPILOG = """\
Sign-off artifact: <out-dir>/<flavor>.content.json (content mode, the default)
or <out-dir>/<flavor>.json (markup mode). Any older sign-off file for the same
flavor and mode is deleted before the run, so a failed run cannot leave a stale
pass behind.

--mode content (default) compares text, not markup (see html_content.py): both
sides become ordered (block type, heading level, text) lists with
class/id/style, scripts, head, svg and generated chrome (TOC, back-to-top,
header brand; --skip-class / --skip-id) dropped, math canonicalized with its
element structure and figures counted as "[figure]" blocks. Per-file and total
counts:
  missing      isodoc text absent from document output (fails the gate); a
               legacy file with no document twin counts all its blocks
  accepted     isodoc text the gate accepts as lost, by class and reason
               (html_content.ACCEPTED_LOSSES: "empty field label"); not missing
  extra        document text with no isodoc counterpart
  retyped      same text, different block type/heading level
  out_of_order common blocks in a different order
conclusion content-parity needs missing <= --max-missing (default 0) and a
non-empty legacy side (otherwise no-baseline).

--mode markup: normalized-HTML diff per file. Normalization: comments dropped,
whitespace collapsed (one inline space kept), attributes/classes sorted, text
and attributes escaped, timestamps and UUIDs masked. conclusion is
parity | divergent | no-html | no-baseline (exit 0 only for parity)."""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=EPILOG,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("flavor")
    ap.add_argument("--isodoc-dir", required=True, help="pre-rendered isodoc (legacy) output")
    ap.add_argument("--document-dir", required=True, help="pre-rendered document output")
    ap.add_argument("--mode", choices=("markup", "content"), default="content",
                    help="content: text-block parity (default); markup: normalized-HTML diff")
    ap.add_argument("--max-missing", type=int, default=0,
                    help="content mode: missing blocks tolerated (default 0)")
    ap.add_argument("--skip-class", action="append", default=None, metavar="CLASS",
                    help="content mode: drop elements with this class (repeatable; replaces defaults)")
    ap.add_argument("--skip-id", action="append", default=None, metavar="ID",
                    help="content mode: drop elements with this id (repeatable; replaces defaults)")
    ap.add_argument("--out-dir", default="parity-signoff")
    a = ap.parse_args(argv)
    stale = signoff_path(a.flavor, a.out_dir, a.mode)
    if os.path.exists(stale):
        os.remove(stale)
    if a.mode == "content":
        files = diff_dirs_content(a.isodoc_dir, a.document_dir,
                                  a.skip_class if a.skip_class is not None else html_content.DEFAULT_SKIP_CLASSES,
                                  a.skip_id if a.skip_id is not None else html_content.DEFAULT_SKIP_IDS)
        doc, path = write_signoff(a.flavor, files, a.out_dir, "content", a.max_missing)
        print(f"{a.flavor}: {doc['conclusion']} {doc['totals']} -> {path}")
        return 0 if doc["conclusion"] == "content-parity" else 1
    doc, path = write_signoff(a.flavor, diff_dirs(a.isodoc_dir, a.document_dir), a.out_dir)
    print(f"{a.flavor}: {doc['conclusion']} {doc['counts']} -> {path}")
    return 0 if doc["conclusion"] == "parity" else 1


if __name__ == "__main__":
    sys.exit(main())
