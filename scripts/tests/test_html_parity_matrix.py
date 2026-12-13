import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import html_parity_matrix as pm

CFG = pm.load()


class MatrixTest(unittest.TestCase):
    def test_every_flavor_is_run_or_named_as_an_exception_with_a_reason(self):
        for name, f in CFG["flavors"].items():
            if "not_run" in f:
                self.assertTrue(f["not_run"].strip(), name)
            else:
                self.assertTrue(f["samples"].startswith("metanorma/mn-samples-"), name)
                self.assertNotIn("private", f["samples"], name)
                self.assertRegex(f["samples_ref"], r"^[0-9a-f]{40}$", name)

    def test_private_flavors_are_not_run(self):
        for name in ("bsi", "jis", "nist", "dsa", "evs", "icc"):
            self.assertIn("not_run", CFG["flavors"][name], name)
        self.assertEqual(sorted(i["flavor"] for i in pm.matrix(CFG)["include"]),
                         sorted(n for n, f in CFG["flavors"].items() if "not_run" not in f))

    def test_matrix_uses_configured_document_limit(self):
        rows = pm.matrix(dict(CFG, max_docs=5))["include"]
        self.assertEqual([row.get("max_docs") for row in rows], [5] * len(rows))

    def test_gemfile_pins_core_and_names_the_flavor_gem(self):
        g = pm.gemfile(CFG, "iec")
        self.assertIn('gem "metanorma-core", "0.2.15"', g)
        self.assertIn('gem "metanorma-iec"', g)

    def v(self, entry, res):
        return pm.verdict(entry, res)[0]

    def test_verdicts(self):
        ok = {"state": "compared", "documents": 3, "conclusion": "content-parity", "missing": 0}
        lost = dict(ok, conclusion="content-missing", missing=5)
        run = {"samples": "x"}
        self.assertEqual(self.v(run, ok), "PASS")
        self.assertEqual(self.v(run, lost), "FAIL")
        self.assertEqual(self.v(dict(run, known={"missing": 5}), lost), "KNOWN")
        self.assertEqual(self.v(dict(run, known={"missing": 4}), lost), "FAIL")       # new loss
        self.assertEqual(self.v(dict(run, known={"missing": 9}), lost), "FAIL")       # stale list
        self.assertEqual(self.v(dict(run, known={"missing": 5}), ok), "FAIL")         # fixed: shrink
        self.assertEqual(self.v(run, None), "FAIL")                                    # skipped
        self.assertEqual(self.v(run, {"state": "error", "stage": "install"}), "FAIL")
        self.assertEqual(self.v(dict(run, known={"error": "install"}), {"state": "error", "stage": "install"}), "KNOWN")
        self.assertEqual(self.v(run, dict(ok, documents=0)), "FAIL")
        self.assertEqual(self.v({"not_run": "private"}, None), "NOT-RUN")

    def test_report_fails_on_missing_result_and_passes_when_all_accounted_for(self):
        cfg = {"flavors": {"a": {"kind": "flavor", "samples": "x"}, "p": {"kind": "flavor", "not_run": "private"}}}
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as locks:
            self.assertFalse(pm.report(cfg, d, locks)[1])
            json.dump({"flavor": "a", "state": "compared", "documents": 1, "conclusion": "content-parity", "missing": 0},
                      open(f"{d}/a.result.json", "w"))
            text, ok = pm.report(cfg, d, locks)
            self.assertFalse(ok)                                   # no pinned lock yet
            self.assertIn("no pinned Gemfile.lock", text)
            open(pm.lock_path("a", locks), "w").close()
            text, ok = pm.report(cfg, d, locks)
            self.assertTrue(ok)
            self.assertIn("| p | flavor | NOT-RUN |", text)

    def test_lock_is_required_only_when_the_gems_installed(self):
        run = {"samples": "x", "known": {"error": "install"}}
        install = {"state": "error", "stage": "install"}
        self.assertEqual(pm.verdict(run, install, locked=False)[0], "KNOWN")
        self.assertEqual(pm.verdict({"samples": "x"}, install, locked=False)[0], "FAIL")
        render = {"state": "error", "stage": "render"}
        self.assertIn("no pinned Gemfile.lock",
                      pm.verdict(dict(run, known={"error": "render"}), render, locked=False)[1])

    def test_record_marks_install_and_render_errors(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(pm.record("a", "success", "failure", "skipped", d, d)["stage"], "install")
            self.assertEqual(pm.record("a", "failure", "skipped", "skipped", d, d)["stage"], "samples")
            self.assertEqual(pm.record("a", "success", "success", "failure", d, d)["stage"], "render")


if __name__ == "__main__":
    unittest.main()
