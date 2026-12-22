import contextlib, io, json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import html_parity_report as report
import html_parity_summary as summary


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def run(old, new, attempted=None, xml_failed=0):
    """Summary of documents given as {name: html}; returns (exit, result)."""
    with tempfile.TemporaryDirectory() as work:
        write(os.path.join(work, "xml.log"), "XML ok doc\n" * (attempted or len(old)) +
              "XML FAILED doc: RuntimeError: x\n" * xml_failed)
        for side, docs in (("isodoc", old), ("document", new)):
            for name, html in docs.items():
                write(os.path.join(work, side, f"{name}.html"), html)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = summary.main("x", work)
    line = out.getvalue().splitlines()[-1]
    return code, json.loads(line[len("RESULT "):])


class SummaryTest(unittest.TestCase):
    def test_same_text_on_every_document_passes(self):
        code, result = run({"0": "<p>Alpha</p>"}, {"0": "<p>Alpha</p>"})
        self.assertEqual((code, result["pass"], result["lost"]), (0, True, 0))

    def test_lost_text_fails_and_is_told_apart_from_merged_text(self):
        code, result = run({"0": "<p>1.1</p><p>Scope</p><p>Gone</p>"},
                           {"0": "<p>1.1 Scope</p>"})
        self.assertEqual(code, 1)
        self.assertEqual((result["lost"], result["not_found"]), (3, 1))

    def test_a_document_that_did_not_render_fails(self):
        code, result = run({"0": "<p>Alpha</p>"}, {"0": "<p>Alpha</p>"}, attempted=2)
        self.assertEqual((code, result["compared"], result["documents"]), (1, 1, 2))

    def test_an_empty_old_page_is_not_a_pass(self):
        code, result = run({"0": ""}, {"0": "<p>Alpha</p>"})
        self.assertEqual((code, result["pass"]), (1, False))

    def test_one_empty_old_page_among_full_ones_is_not_a_pass(self):
        docs = {"0": "<p>Alpha</p>", "1": ""}
        code, result = run(docs, docs)
        self.assertEqual((code, result["lost"], result["pass"]), (1, 0, False))

    def test_passing_flavor_is_class_pass(self):
        _, result = run({"0": "<p>Alpha</p>"}, {"0": "<p>Alpha</p>"})
        self.assertEqual(result["class"], "pass")

    def test_lost_text_on_every_compared_document_is_content_loss(self):
        _, result = run({"0": "<p>Alpha</p><p>Gone</p>"}, {"0": "<p>Alpha</p>"})
        self.assertEqual((result["class"], result["old_blocks"], result["lost"]),
                         ("content", 2, 1))

    def test_a_failed_xml_step_is_a_setup_error_even_with_loss(self):
        _, result = run({"0": "<p>Alpha</p><p>Gone</p>"}, {"0": "<p>Alpha</p>"}, xml_failed=2)
        self.assertEqual((result["class"], result["xml_failed"], result["documents"], result["lost"]),
                         ("setup", 2, 3, 1))

    def test_a_document_one_engine_did_not_render_is_a_setup_error(self):
        _, result = run({"0": "<p>Alpha</p>", "1": "<p>Beta</p>"}, {"0": "<p>Alpha</p>"})
        self.assertEqual((result["class"], result["old_failed"], result["new_failed"]),
                         ("setup", 0, 1))

    def test_a_blank_old_page_is_a_setup_error(self):
        _, result = run({"0": ""}, {"0": "<p>Alpha</p>"})
        self.assertEqual((result["class"], result["empty_old"]), ("setup", 1))


class ReportTest(unittest.TestCase):
    def row(self, text, name="iso", entry=None):
        with tempfile.TemporaryDirectory() as results:
            if text is not None:
                write(os.path.join(results, f"html-parity-{name}", "result.txt"), text)
            return report.row(name, entry or {}, results)

    def test_flavor_that_is_not_run_shows_its_reason(self):
        self.assertIn("archived", self.row(None, entry={"not_run": "archived"}))

    def result(self, **fields):
        r = {"pass": False, "class": "content", "documents": 2, "compared": 2,
             "xml_failed": 0, "old_failed": 0, "new_failed": 0, "empty_old": 0,
             "old_blocks": 10, "lost": 3, "not_found": 1}
        r.update(fields)
        return self.row("RESULT " + json.dumps(r) + "\n")

    def test_missing_result_is_unverified(self):
        self.assertIn("**unverified**", self.row(None))

    def test_empty_result_file_is_unverified(self):
        self.assertIn("**unverified**", self.row(""))

    def test_failed_stage_is_a_named_setup_error(self):
        line = self.row("RESULT iso error old-install\n")
        self.assertIn("| **unverified** | setup |", line)
        self.assertIn("error old-install", line)

    def test_only_a_passing_result_is_passed(self):
        self.assertIn("| passed | pass | 2/2 | 10 | 0 | 0 |",
                      self.result(**{"pass": True, "class": "pass", "lost": 0, "not_found": 0}))

    def test_content_loss_is_a_failure_with_its_counts(self):
        self.assertIn("| **failed (real loss)** | content | 2/2 | 10 | 3 | 1 |", self.result())

    def test_setup_error_is_unverified_and_names_the_stage(self):
        line = self.result(**{"class": "setup", "compared": 0, "xml_failed": 2})
        self.assertIn("| **unverified** | setup | 0/2 |", line)
        self.assertIn("failed: xml 2", line)

    def test_blank_old_page_is_named(self):
        line = self.result(**{"class": "setup", "empty_old": 1})
        self.assertIn("blank old page 1", line)


if __name__ == "__main__":
    unittest.main()
