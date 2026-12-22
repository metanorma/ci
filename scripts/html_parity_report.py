#!/usr/bin/env python3
"""html_parity_report.py RESULTS_DIR: Markdown table of every flavor.

Verdict: passed; failed (real loss) when every document was compared and the
new HTML loses text; unverified when a setup error kept documents out of the
comparison, so loss cannot be judged yet.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
VERDICT = {"pass": "passed", "content": "**failed (real loss)**", "setup": "**unverified**"}


def unverified(name, note):
    return f"| {name} | **unverified** | setup | | | | | {note} |"


def setup_note(r):
    stages = [f"{stage} {r[key]}" for stage, key in
              (("xml", "xml_failed"), ("old", "old_failed"), ("new", "new_failed")) if r[key]]
    note = f"failed: {', '.join(stages)}" if stages else ""
    if r["empty_old"]:
        note += ("; " if note else "") + f"blank old page {r['empty_old']}"
    return note or "no document rendered"


def row(name, entry, results):
    if "not_run" in entry:
        return f"| {name} | not run | | | | | | {entry['not_run']} |"
    path = os.path.join(results, f"html-parity-{name}", "result.txt")
    if not os.path.exists(path):
        return unverified(name, "no result")
    with open(path) as fh:
        lines = [l for l in fh if l.startswith((f"RESULT {name} ", "RESULT {"))]
    if not lines:
        return unverified(name, "no result")
    text = lines[-1][len("RESULT "):].strip()
    if not text.startswith("{"):
        return unverified(name, text[len(name):].strip())
    r = json.loads(text)
    note = setup_note(r) if r["class"] == "setup" else ""
    return (f"| {name} | {VERDICT[r['class']]} | {r['class']} | {r['compared']}/{r['documents']} "
            f"| {r['old_blocks']} | {r['lost']} | {r['not_found']} | {note} |")


def main(results):
    with open(os.path.join(HERE, "html_parity_flavors.json")) as fh:
        flavors = json.load(fh)["flavors"]
    print("## HTML parity: old (isodoc) against new (document)\n")
    print("Lost: blocks of the old HTML missing from the new. Not found: lost blocks whose "
          "text appears nowhere in the new page. Text only, not visual layout. "
          "Unverified: a setup error kept documents out of the comparison.\n")
    print("| flavor | verdict | class | documents compared | old blocks | lost | not found | note |")
    print("|---|---|---|---|---|---|---|---|")
    for name, entry in flavors.items():
        print(row(name, entry, results))


if __name__ == "__main__":
    main(sys.argv[1])
