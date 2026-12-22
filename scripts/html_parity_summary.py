#!/usr/bin/env python3
"""html_parity_summary.py FLAVOR WORK_DIR: one RESULT line for a flavor.

A flavor passes only when every sample document was rendered by both engines
and no block of the old HTML is lost. "not found" counts the lost blocks whose
text appears nowhere in the new page; the rest moved, merged or split.
"""
import glob, json, os, re, sys

import html_content as h
import html_parity


def squash(text):
    return re.sub(r"\s+", "", text).casefold()


def read(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def main(flavor, work):
    with open(os.path.join(work, "xml.log")) as fh:
        total = sum(1 for line in fh if line.startswith(("XML ok ", "XML FAILED ")))
    both = missing = gone = old_blocks = empty_old = 0
    lost = {}
    for old in sorted(glob.glob(os.path.join(work, "isodoc", "*.html"))):
        new = os.path.join(work, "document", os.path.basename(old))
        if not os.path.exists(new):
            continue
        both += 1
        legacy = h.extract_blocks(read(old))
        current = h.extract_blocks(read(new))
        compared = h.compare_blocks(legacy, current, max_report=10**6)
        whole = squash(" ".join(block[2] for block in current))
        old_blocks += len(legacy)
        empty_old += not legacy
        missing += compared["missing"]
        lost[os.path.basename(old)] = compared["missing_blocks"]
        gone += sum(1 for m in compared["missing_blocks"] if squash(m["text"]) not in whole)
    if both:
        html_parity.main([flavor, "--mode", "content", "--max-missing", "0",
                          "--isodoc-dir", os.path.join(work, "isodoc"),
                          "--document-dir", os.path.join(work, "document"),
                          "--out-dir", os.path.join(work, "signoff")])
        # the comparator's report keeps only 20 blocks a document
        with open(os.path.join(work, "signoff", f"{flavor}.lost.json"), "w", encoding="utf-8") as fh:
            json.dump(lost, fh, ensure_ascii=False, indent=1)
    passed = 0 < both == total and not empty_old and missing == 0
    print("RESULT " + json.dumps({"flavor": flavor, "pass": passed, "documents": total,
                                  "compared": both, "old_blocks": old_blocks,
                                  "lost": missing, "not_found": gone}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
