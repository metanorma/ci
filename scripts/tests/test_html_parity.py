import json, os, tempfile, unittest, sys
from unittest.mock import patch
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import html_parity as hp
import html_content as hc

FX = os.path.join(os.path.dirname(__file__), "fixtures")


class ParityTest(unittest.TestCase):
    def test_identical_pair_is_parity(self):
        files = hp.diff_dirs(f"{FX}/same/a", f"{FX}/same/b")
        self.assertEqual([f["status"] for f in files], ["identical"])
        self.assertEqual(hp.conclusion(files), "parity")

    def test_differing_pair_is_divergent_with_diff(self):
        files = hp.diff_dirs(f"{FX}/diff/a", f"{FX}/diff/b")
        self.assertEqual(files[0]["status"], "differs")
        self.assertTrue(any("changed" in l for l in files[0]["diff"]))
        self.assertEqual(hp.conclusion(files), "divergent")

    def test_normalize_masks_volatile_and_sorts(self):
        n = hp.normalize_html('<p class="z a" id="1">t 2026-01-01T00:00:00Z</p>')
        self.assertIn('class="a z"', n)
        self.assertIn("TIMESTAMP", n)

    def test_cli_writes_signoff_and_exit_code(self):
        with tempfile.TemporaryDirectory() as out:
            rc = hp.main(["iso", "--mode", "markup", "--isodoc-dir", f"{FX}/diff/a",
                          "--document-dir", f"{FX}/diff/b", "--out-dir", out])
            self.assertEqual(rc, 1)
            doc = json.load(open(os.path.join(out, "iso.json")))
            self.assertEqual(doc["conclusion"], "divergent")
            rc = hp.main(["iso", "--mode", "markup", "--isodoc-dir", f"{FX}/same/a",
                          "--document-dir", f"{FX}/same/b", "--out-dir", out])
            self.assertEqual(rc, 0)


class ContentParityTest(unittest.TestCase):
    def blocks(self, rel):
        with open(os.path.join(FX, "content", rel)) as fh:
            return hc.extract_blocks(fh.read())

    def test_extract_drops_markup_chrome_and_canonicalizes_math(self):
        b = self.blocks("ok/b/doc.html")
        texts = [x[2] for x in b]
        self.assertEqual(texts, ["1 Scope", "This document applies to rice.", "Mass",
                                 "[math: <mi>m</mi><mo>=</mo><mn>2</mn>]", "First item"])
        self.assertEqual(b[0][:2], ("heading", 1))

    def test_different_markup_same_content_is_parity(self):
        files = hp.diff_dirs_content(f"{FX}/content/ok/a", f"{FX}/content/ok/b")
        self.assertEqual(files[0]["status"], "content-ok")
        self.assertEqual(files[0]["missing"], 0)
        self.assertEqual(hp.html_content.content_conclusion(files), "content-parity")
        # the markup gate sees these two as different
        self.assertEqual(hp.conclusion(hp.diff_dirs(f"{FX}/content/ok/a", f"{FX}/content/ok/b")), "divergent")

    def test_missing_retyped_extra_are_counted(self):
        f = hp.diff_dirs_content(f"{FX}/content/lost/a", f"{FX}/content/lost/b")[0]
        self.assertEqual((f["missing"], f["retyped"], f["extra"]), (1, 1, 1))
        self.assertEqual(f["missing_blocks"][0]["text"], "Lost sentence about moisture.")
        self.assertEqual(f["retyped_blocks"][0]["document"], "heading3")

    def test_reflowed_text_is_missing(self):
        a = [("text", 0, "Part 1: Rice")]
        b = [("text", 0, "Cereals - PART 1: RICE")]
        r = hc.compare_blocks(a, b)
        self.assertEqual(r["missing"], 1)

    def test_order_changes_are_reported(self):
        a = [("text", 0, "one"), ("text", 0, "two"), ("text", 0, "three")]
        r = hc.compare_blocks(a, [a[2], a[0], a[1]])
        self.assertEqual((r["missing"], r["out_of_order"]), (0, 1))

    def test_threshold_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as out:
            args = ["iec", "--mode", "content", "--isodoc-dir", f"{FX}/content/lost/a",
                    "--document-dir", f"{FX}/content/lost/b", "--out-dir", out]
            self.assertEqual(hp.main(args), 1)
            doc = json.load(open(os.path.join(out, "iec.content.json")))
            self.assertEqual(doc["conclusion"], "content-missing")
            self.assertEqual(doc["totals"]["missing"], 1)
            self.assertEqual(hp.main(args + ["--max-missing", "1"]), 0)
            self.assertEqual(hp.main(["iec", "--isodoc-dir", f"{FX}/content/ok/a",
                                      "--document-dir", f"{FX}/content/ok/b", "--out-dir", out]), 0)

    def test_skip_class_is_configurable(self):
        h = '<div class="brand"><p>Logo text</p></div><p>Body</p>'
        self.assertEqual(len(hc.extract_blocks(h)), 2)
        self.assertEqual(len(hc.extract_blocks(h, skip_classes=["brand"])), 1)

    def run_cli(self, a_html, b_html, out, *extra):
        with tempfile.TemporaryDirectory() as d:
            for side, h in (("a", a_html), ("b", b_html)):
                os.makedirs(f"{d}/{side}")
                if h is not None:
                    open(f"{d}/{side}/x.html", "w").write(h)
            return hp.main(["f", "--isodoc-dir", f"{d}/a", "--document-dir", f"{d}/b", "--out-dir", out, *extra])

    def test_empty_legacy_baseline_fails(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(self.run_cli(None, "<p>Only new</p>", out), 1)
            self.assertEqual(json.load(open(f"{out}/f.content.json"))["conclusion"], "no-baseline")
            self.assertEqual(self.run_cli(None, "<p>Only new</p>", out, "--mode", "markup"), 1)
            self.assertEqual(json.load(open(f"{out}/f.json"))["conclusion"], "no-baseline")

    def test_stale_signoff_is_removed_before_a_run(self):
        with tempfile.TemporaryDirectory() as out:
            open(f"{out}/f.content.json", "w").write('{"conclusion": "content-parity"}')
            self.assertEqual(hp.main(["f", "--isodoc-dir", "/nonexistent-a", "--document-dir", "/nonexistent-b",
                                      "--out-dir", out]), 1)
            self.assertEqual(json.load(open(f"{out}/f.content.json"))["conclusion"], "no-html")

    def test_empty_markup_files_do_not_prove_parity(self):
        with tempfile.TemporaryDirectory() as out:
            for baseline in ("", " \n<!-- no output -->"):
                for document in (baseline, "<p>Only new</p>", None):
                    with self.subTest(baseline=baseline, document=document):
                        self.assertEqual(self.run_cli(baseline, document, out, "--mode", "markup"), 1)
                        with open(f"{out}/f.json") as report:
                            self.assertEqual(json.load(report)["conclusion"], "no-baseline")

    def test_math_text_cannot_impersonate_structure(self):
        a = hc.extract_blocks("<math><mi>x</mi></math>")
        b = hc.extract_blocks("<math>&lt;mi&gt;x&lt;/mi&gt;</math>")
        self.assertEqual(hc.compare_blocks(a, b)["missing"], 1)

    def test_read_failure_removes_stale_signoff_in_both_modes(self):
        with tempfile.TemporaryDirectory() as out:
            for mode in ("content", "markup"):
                with self.subTest(mode=mode):
                    path = hp.signoff_path("f", out, mode)
                    with open(path, "w") as report:
                        json.dump({"conclusion": "parity"}, report)
                    with patch.object(hp, "_read", side_effect=OSError("read failed")):
                        with self.assertRaises(OSError):
                            self.run_cli("<p>Text</p>", "<p>Text</p>", out, "--mode", mode)
                    self.assertFalse(os.path.exists(path))

    def test_split_merged_and_recased_text_is_missing(self):
        for legacy, document in (("<p>one two</p>", "<p>one</p><p>two</p>"),
                                 ("<p>one</p><p>two</p>", "<p>one two</p>"),
                                 ("<p>One</p>", "<p>ONE</p>")):
            with self.subTest(legacy=legacy, document=document):
                self.assertGreater(hc.compare_blocks(hc.extract_blocks(legacy),
                                                     hc.extract_blocks(document))["missing"], 0)

    def test_math_annotations_drop_the_entire_subtree(self):
        a = hc.extract_blocks("<p><math><semantics><mi>x</mi></semantics></math> tail</p>")
        b = hc.extract_blocks('<p><math><semantics><mrow><mi>x</mi></mrow>'
                              '<annotation-xml><math><mi>ignored</mi></math></annotation-xml>'
                              '</semantics></math> tail</p>')
        self.assertEqual(a, b)

    def test_totals_count_a_legacy_only_file_as_missing(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            os.makedirs(f"{d}/a"); os.makedirs(f"{d}/b")
            open(f"{d}/a/gone.html", "w").write("<p>One</p><p>Two</p>")
            open(f"{d}/a/kept.html", "w").write("<p>Same</p>")
            open(f"{d}/b/kept.html", "w").write("<p>Same</p>")
            self.assertEqual(hp.main(["f", "--isodoc-dir", f"{d}/a", "--document-dir", f"{d}/b", "--out-dir", out]), 1)
            doc = json.load(open(f"{out}/f.content.json"))
            self.assertEqual((doc["conclusion"], doc["totals"]["missing"]), ("content-missing", 2))

    def test_math_structure_is_kept(self):
        a = hc.extract_blocks("<p><math><msup><mi>x</mi><mn>2</mn></msup></math></p>")
        b = hc.extract_blocks("<p><math><mi>x</mi><mn>2</mn></math></p>")
        self.assertNotEqual(a, b)
        self.assertEqual(hc.compare_blocks(a, b)["missing"], 1)

    def test_lost_figure_fails(self):
        a = hc.extract_blocks('<figure><img src="a.png" alt="A"><figcaption>Fig 1</figcaption></figure>'
                              '<figure><svg><g></g></svg></figure>')
        b = hc.extract_blocks('<figure><figcaption>Fig 1</figcaption></figure>'
                              '<figure><svg><g></g></svg></figure>')
        self.assertEqual([x[0] for x in a].count("figure"), 2)
        r = hc.compare_blocks(a, b)
        self.assertEqual(r["missing"], 1)
        self.assertEqual(r["missing_blocks"][0]["type"], "figure")

    def test_bare_hidden_attribute_is_skipped(self):
        self.assertEqual([b[2] for b in hc.extract_blocks("<p hidden>Secret</p><p>Shown</p>")], ["Shown"])

    def test_hidden_line_break_does_not_add_content(self):
        self.assertEqual(hc.extract_blocks("<p>a<br hidden>b</p>"),
                         hc.extract_blocks("<p>ab</p>"))
        self.assertEqual(hc.extract_blocks("<p>a<br>b</p>"),
                         hc.extract_blocks("<p>a b</p>"))

    def test_empty_field_label_is_an_accepted_loss_not_missing(self):
        f = hc.compare_blocks([("text", None, "Secretariat:"), ("text", None, "Note: keep this"),
                               ("heading", 2, "Scope:")], [])
        self.assertEqual(f["accepted"], 1)
        self.assertEqual(f["accepted_blocks"][0]["class"], "empty field label")
        self.assertEqual([b["text"] for b in f["missing_blocks"]], ["Note: keep this", "Scope:"])

    def test_underscore_only_paragraph_is_a_rule_not_content(self):
        texts = [b[2] for b in hc.extract_blocks("<p>Org</p><p>____________</p><p>snake_case__name</p>")]
        self.assertEqual(texts, ["Org", "snake_case__name"])

    def test_markup_mode_keeps_inline_spaces_and_escapes_text(self):
        self.assertNotEqual(hp.normalize_html("<p>a <b>b</b></p>"), hp.normalize_html("<p>a<b>b</b></p>"))
        self.assertNotEqual(hp.normalize_html("<p>&lt;b&gt;</p>"), hp.normalize_html("<p><b></p>"))


if __name__ == "__main__":
    unittest.main()
