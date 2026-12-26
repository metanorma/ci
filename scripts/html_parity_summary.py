#!/usr/bin/env python3
"""html_parity_summary.py FLAVOR WORK_DIR: one RESULT line for a flavor.

A flavor passes only when every sample document was rendered by both engines
and no block of the old HTML is lost. "not found" counts the lost blocks whose
text appears nowhere in the new page; the rest moved, merged or split.

"class" tells a failure's cause apart: "setup" when some document never
reached the comparison (XML step, either engine, or a blank old page), so loss
cannot be judged for the flavor yet; "content" when every document was
compared and the new HTML loses blocks; "pass" otherwise.
"""
import glob, json, os, re, sys

import html_content as h
import html_parity


def squash(text):
    return re.sub(r"\s+", "", text).casefold()


def read(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def rendered(work, side):
    return {os.path.basename(p) for p in glob.glob(os.path.join(work, side, "*.html"))}


def main(flavor, work):
    with open(os.path.join(work, "xml.log")) as fh:
        steps = [line for line in fh if line.startswith(("XML ok ", "XML FAILED "))]
    total = len(steps)
    xml_ok = sum(1 for line in steps if line.startswith("XML ok "))
    old_side, new_side = rendered(work, "isodoc"), rendered(work, "document")
    both = missing = gone = old_blocks = empty_old = 0
    lost = {}
    for name in sorted(old_side & new_side):
        old = os.path.join(work, "isodoc", name)
        new = os.path.join(work, "document", name)
        both += 1
        legacy = h.extract_blocks(read(old))
        current = h.extract_blocks(read(new))
        compared = h.compare_blocks(legacy, current, max_report=10**6)
        whole = squash(" ".join(block[2] for block in current))
        old_blocks += len(legacy)
        empty_old += not legacy
        missing += compared["missing"]
        lost[name] = compared["missing_blocks"]
        gone += sum(1 for m in compared["missing_blocks"] if squash(m["text"]) not in whole)
    if both:
        html_parity.main([flavor, "--mode", "content", "--max-missing", "0",
                          "--isodoc-dir", os.path.join(work, "isodoc"),
                          "--document-dir", os.path.join(work, "document"),
                          "--out-dir", os.path.join(work, "signoff")])
        # the comparator's report keeps only 20 blocks a document
        with open(os.path.join(work, "signoff", f"{flavor}.lost.json"), "w", encoding="utf-8") as fh:
            json.dump(lost, fh, ensure_ascii=False, indent=1)
    complete = 0 < both == total and not empty_old
    passed = complete and missing == 0
    kind = "pass" if passed else "content" if complete else "setup"
    print("RESULT " + json.dumps({"flavor": flavor, "pass": passed, "class": kind,
                                  "documents": total, "compared": both,
                                  "xml_failed": total - xml_ok,
                                  "old_failed": xml_ok - len(old_side),
                                  "new_failed": xml_ok - len(new_side),
                                  "empty_old": empty_old, "old_blocks": old_blocks,
                                  "lost": missing, "not_found": gone}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
