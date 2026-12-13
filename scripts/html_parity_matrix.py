#!/usr/bin/env python3
"""Per-flavor driver for the old-vs-new HTML gate (ci#507, Step 13).

Subcommands (config: html_parity_flavors.json next to this file):
  matrix                      print the GitHub Actions matrix of runnable flavors
  gemfile FLAVOR              print the Gemfile for one flavor
  lock FLAVOR                 print the path of the flavor's pinned Gemfile.lock
  record FLAVOR ...           write result/<flavor>.json from the step outcomes
  report RESULTS_DIR          check every flavor, write a Markdown summary to
                              stdout, exit 1 on any failure
"""
import argparse, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "html_parity_flavors.json")
LOCKS = os.path.join(HERE, "html_parity_locks")


def lock_path(flavor, locks=LOCKS):
    return os.path.join(locks, f"{flavor}.Gemfile.lock")


def load(path=CONFIG):
    with open(path) as fh:
        return json.load(fh)


def matrix(cfg):
    return {"include": [{"flavor": n, "base": f["base"], "samples": f["samples"],
                         "samples_ref": f["samples_ref"], "max_docs": cfg["max_docs"]}
                        for n, f in cfg["flavors"].items() if "not_run" not in f]}


def gemfile(cfg, flavor):
    f = cfg["flavors"][flavor]
    lines = ['source "https://rubygems.org"']
    gems = dict(cfg["core_gems"])
    gems.update({g: None for g in f["gems"]})
    for name, ver in gems.items():
        lines.append(f'gem "{name}"' + (f', "{ver}"' if ver else ""))
    return "\n".join(lines) + "\n"


def record(flavor, samples, install, render, work, out):
    """samples/install/render are step outcomes (success|failure|skipped)."""
    res = {"flavor": flavor}
    sign = os.path.join(out, f"{flavor}.content.json")
    if samples != "success":
        res.update(state="error", stage="samples")
    elif install != "success":
        res.update(state="error", stage="install")
    elif render != "success":
        res.update(state="error", stage="render")
        failed = os.path.join(work, "failed.txt")
        if os.path.exists(failed):
            res["detail"] = open(failed).read().strip().splitlines()[:5]
    elif os.path.exists(sign):
        d = json.load(open(sign))
        docs = [l for l in open(os.path.join(work, "documents.txt")).read().splitlines() if l]
        res.update(state="compared", documents=len(docs), conclusion=d["conclusion"],
                   totals=d["totals"], missing=d["totals"]["missing"])
    else:
        res.update(state="error", stage="compare")
    os.makedirs(out, exist_ok=True)
    for name in ("documents.txt", "failed.txt"):   # keep them with the uploaded result
        if os.path.exists(os.path.join(work, name)):
            shutil.copy(os.path.join(work, name), os.path.join(out, f"{flavor}.{name}"))
    with open(os.path.join(out, f"{flavor}.result.json"), "w") as fh:
        json.dump(res, fh, indent=2)
        fh.write("\n")
    return res


def verdict(entry, res, locked=True):
    """(status, text) for one flavor. status: PASS KNOWN NOT-RUN FAIL."""
    if "not_run" in entry:
        return "NOT-RUN", entry["not_run"]
    # a flavor whose samples or gems cannot be fetched produces no lock
    unlockable = bool(res) and res.get("stage") in ("samples", "install")
    if not locked and not unlockable:
        return "FAIL", "no pinned Gemfile.lock: counts are not reproducible; commit the lock this run uploaded"
    if res is None:
        return "FAIL", "no result: the job did not run or did not report"
    known = entry.get("known")
    if res["state"] == "error":
        if known and known.get("error") == res["stage"]:
            return "KNOWN", f"{res['stage']} error, allowlisted"
        return "FAIL", f"{res['stage']} error" + (f": {res['detail']}" if res.get("detail") else "")
    if res["documents"] < 1:
        return "FAIL", "no documents compared"
    if res["conclusion"] == "no-baseline":
        return "FAIL", "empty legacy baseline"
    m = res["missing"]
    if known and "missing" in known:
        a = known["missing"]
        if m > a:
            return "FAIL", f"new loss: {m} lost blocks, allowlist {a}"
        if m < a:
            return "FAIL", f"allowlist is stale: {m} lost blocks, allowlist {a}; lower it"
        return "KNOWN", f"{m} lost blocks, allowlisted"
    if known:
        return "FAIL", f"allowlist entry is stale: result is {m} lost blocks; remove it"
    return ("PASS", "no lost blocks") if m == 0 else ("FAIL", f"{m} lost blocks")


def report(cfg, results_dir, locks=LOCKS):
    rows, ok = [], True
    seen = set()
    for name, entry in cfg["flavors"].items():
        p = os.path.join(results_dir, f"{name}.result.json")
        res = json.load(open(p)) if os.path.exists(p) else None
        seen.add(name)
        status, text = verdict(entry, res, locked=os.path.exists(lock_path(name, locks)))
        ok &= status != "FAIL"
        docs = res.get("documents", "") if res else ""
        miss = res.get("missing", "") if res and res["state"] == "compared" else ""
        rows.append((name, entry["kind"], status, docs, miss, text))
    extra = sorted(f[:-12] for f in (os.listdir(results_dir) if os.path.isdir(results_dir) else [])
                   if f.endswith(".result.json") and f[:-12] not in seen)
    for name in extra:
        rows.append((name, "?", "FAIL", "", "", "result for a flavor that is not in the config"))
        ok = False
    counts = {}
    for r in rows:
        counts[r[2]] = counts.get(r[2], 0) + 1
    out = ["## HTML parity: old (isodoc) against new (document), every flavor", "",
           "Overall: **" + ("PASS" if ok else "FAIL") + "** (" +
           ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + ")", "",
           "| flavor | kind | result | documents | lost blocks | detail |", "|---|---|---|---|---|---|"]
    out += [f"| {n} | {k} | {s} | {d} | {m} | {t} |" for n, k, s, d, m, t in rows]
    out += ["", "NOT-RUN rows are the exception list in `scripts/html_parity_flavors.json` (`not_run`); "
            "KNOWN rows are the `known` allowlist with accepted loss counts."]
    return "\n".join(out) + "\n", ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("matrix")
    sub.add_parser("gemfile").add_argument("flavor")
    sub.add_parser("lock").add_argument("flavor")
    r = sub.add_parser("record")
    r.add_argument("flavor")
    r.add_argument("--samples", required=True)
    r.add_argument("--install", required=True)
    r.add_argument("--render", required=True)
    r.add_argument("--work", required=True)
    r.add_argument("--out", required=True)
    sub.add_parser("report").add_argument("results")
    ap.add_argument("--config", default=CONFIG)
    a = ap.parse_args(argv)
    cfg = load(a.config)
    if a.cmd == "matrix":
        print(json.dumps(matrix(cfg)))
    elif a.cmd == "gemfile":
        sys.stdout.write(gemfile(cfg, a.flavor))
    elif a.cmd == "lock":
        print(lock_path(a.flavor))
    elif a.cmd == "record":
        record(a.flavor, a.samples, a.install, a.render, a.work, a.out)
    else:
        text, ok = report(cfg, a.results)
        sys.stdout.write(text)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
