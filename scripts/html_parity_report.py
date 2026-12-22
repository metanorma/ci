#!/usr/bin/env python3
"""html_parity_report.py RESULTS_DIR: Markdown table of every flavor."""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def row(name, entry, results):
    if "not_run" in entry:
        return f"| {name} | not run | | | | {entry['not_run']} |"
    path = os.path.join(results, f"html-parity-{name}", "result.txt")
    if not os.path.exists(path):
        return f"| {name} | **not signed off** | | | | no result |"
    with open(path) as fh:
        lines = [l for l in fh if l.startswith((f"RESULT {name} ", "RESULT {"))]
    if not lines:
        return f"| {name} | **not signed off** | | | | no result |"
    line = lines[-1]
    text = line[len("RESULT "):].strip()
    if not text.startswith("{"):
        return f"| {name} | **not signed off** | | | | {text[len(name):].strip()} |"
    r = json.loads(text)
    state = "signed off" if r["pass"] else "**not signed off**"
    return f"| {name} | {state} | {r['compared']}/{r['documents']} | {r['lost']} | {r['not_found']} | |"


def main(results):
    with open(os.path.join(HERE, "html_parity_flavors.json")) as fh:
        flavors = json.load(fh)["flavors"]
    print("## HTML parity: old (isodoc) against new (document)\n")
    print("Lost: blocks of the old HTML missing from the new. Not found: lost blocks whose "
          "text appears nowhere in the new page. Text only, not visual layout.\n")
    print("| flavor | result | documents compared | lost | not found | note |")
    print("|---|---|---|---|---|---|")
    for name, entry in flavors.items():
        print(row(name, entry, results))


if __name__ == "__main__":
    main(sys.argv[1])
