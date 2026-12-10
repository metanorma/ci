#!/usr/bin/env python3
"""Content-parity model for the two-engine HTML gate (ci#507).

The isodoc and document engines use different markup (CSS classes, wrappers,
ids, TOC, scripts, header chrome), so a markup diff is not a useful gate.
Ronald's rule on metanorma-document#114 is "nothing lost vs legacy". This
module reduces each HTML file to an ordered list of text blocks

    (type, level, text)     type: heading | li | cell | text

and reports which legacy (isodoc) blocks are missing from the document engine
output, which are extra, which only changed block type (retyped), which are
and whether the common blocks keep their order. Only "missing" fails the
gate; text that was split, merged or re-cased is missing, not matched.

Dropped before comparison: class/id/style/other attributes, head, script,
style, svg, button, noscript, and any subtree whose id or class matches the
skip lists (generated TOC, back-to-top, brand chrome; see DEFAULT_SKIP_*).
Inline wrappers (span, a, b, i, em, ...) are collapsed into their block's
text. MathML is canonicalized to "[math: <tokens>]", keeping its element
structure (mrow wrappers are transparent). Every img, and every svg or object
inside a figure, becomes a "[figure]" block so a lost figure is a missing block.
"""
import html
import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from html.parser import HTMLParser

VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col",
        "embed", "source", "track", "wbr"}
ALWAYS_SKIP = {"head", "script", "style", "svg", "button", "noscript", "template"}
# Generated chrome, configurable on the CLI (--skip-class / --skip-id).
DEFAULT_SKIP_CLASSES = ("toc", "toc-link", "toc-list", "toc-entry", "back-to-top",
                        "skip-nav", "doc-header", "header-brand", "brand-logo",
                        "doc-footer", "sidebar", "nav-toggle")
DEFAULT_SKIP_IDS = ("toc", "toggle", "doc-header", "back-to-top",
                    "boilerplate-license-destination", "boilerplate-copyright-destination")
HEADING = re.compile(r"h([1-6])$")
BLOCK_LI, BLOCK_CELL = {"li"}, {"td", "th"}
# Elements that start a new block of plain text.
BLOCK_TEXT = {"p", "div", "dt", "dd", "caption", "figcaption", "pre", "blockquote",
              "section", "article", "aside", "header", "footer", "main", "nav",
              "ul", "ol", "dl", "table", "thead", "tbody", "tfoot", "tr", "figure",
              "details", "summary", "body", "html", "address", "fieldset", "form"}
MATH_SKIP = {"annotation", "annotation-xml"}
MATH_TRANSPARENT = {"mrow"}
FIGURE_TAGS = {"svg", "object"}
# A paragraph that is only a typed run of underscores is a hand-drawn rule
# (IEC cover filler under the organisation name); the document engine draws
# it with <hr class="cover-separator">, so it carries no content (ci#566).
RULE_ONLY = re.compile(r"_{3,}$")
# Legacy losses the gate accepts, each as its own class with its reason. They
# are reported under "accepted", never counted as missing.
#   empty field label: a short "Label:" paragraph with nothing after the colon.
#   The legacy cover printed the label of an empty field (IEC "Secretariat:");
#   the new renderer omits labels of empty fields by design.
ACCEPTED_LOSSES = (
    ("empty field label", re.compile(r"[^\W\d_][\w'’-]*(?: [\w'’-]+){0,3}:$"),
     "the legacy cover printed the label of an empty field; "
     "the new renderer omits labels of empty fields"),
)


def accepted_loss(block_type, text):
    """(class, reason) when a lost legacy text block is an accepted loss."""
    if block_type != "text":
        return None
    for name, pattern, reason in ACCEPTED_LOSSES:
        if pattern.match(text):
            return name, reason
    return None


def clean(text):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[​-‍⁠﻿]", "", text)
    return " ".join(text.split())


class _Blocks(HTMLParser):
    def __init__(self, skip_classes, skip_ids):
        super().__init__(convert_charrefs=True)
        self.skip_classes, self.skip_ids = set(skip_classes), set(skip_ids)
        self.blocks = []
        self.stack = []          # (tag, skipped)
        self.skip = 0            # depth of skipped ancestors
        self.ctx = [("text", 0)]  # block context stack
        self.buf = []
        self.math = None         # token list while inside <math>
        self.math_depth = 0

    # -- block bookkeeping
    def _flush(self):
        text = clean("".join(self.buf))
        self.buf = []
        if text and not RULE_ONLY.match(text):
            self.blocks.append((*self.ctx[-1], text))

    def _hidden(self, a):
        """True when this element, or any ancestor, is dropped from the output."""
        return (self.skip > 0
                or a.get("id") in self.skip_ids
                or bool(self.skip_classes & set((a.get("class") or "").split()))
                or "hidden" in a
                or a.get("aria-hidden") == "true")

    def _figure(self):
        if self.math is None:
            self._flush()
            self.blocks.append(("figure", 0, "[figure]"))

    def _kind(self, tag):
        m = HEADING.match(tag)
        if m:
            return ("heading", int(m.group(1)))
        if tag in BLOCK_LI:
            return ("li", 0)
        if tag in BLOCK_CELL:
            return ("cell", 0)
        return None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in VOID:
            if tag == "br" and not self._hidden(a) and self.math is None:
                self.buf.append(" ")
            elif tag == "img" and not self._hidden(a):
                self._figure()
            return
        if tag in FIGURE_TAGS and not self._hidden(a) and any(t == "figure" for t, _ in self.stack):
            self._figure()
        skipped = (tag in ALWAYS_SKIP or self._hidden(a)
                   or (self.math is not None and tag in MATH_SKIP))
        self.stack.append((tag, skipped))
        if skipped:
            self.skip += 1
            return
        if tag == "math":
            self.math, self.math_depth = [], 1
            return
        if self.math is not None:
            self.math_depth += 1
            if tag not in MATH_TRANSPARENT and tag not in MATH_SKIP and not self._in_annotation():
                self.math.append(f"<{tag}>")
            return
        kind = self._kind(tag)
        if kind or tag in BLOCK_TEXT:
            self._flush()
            self.ctx.append(kind or ("text", 0))

    def handle_endtag(self, tag):
        if tag in VOID or not any(t == tag for t, _ in self.stack):
            return
        while self.stack:                 # pop to the matching open tag
            t, skipped = self.stack.pop()
            if skipped:
                self.skip -= 1
            elif t == "math" and self.math is not None and self.math_depth == 1:
                self.buf.append(f" [math: {''.join(self.math)}] ")
                self.math, self.math_depth = None, 0
            elif self.math is not None:
                self.math_depth -= 1
                if t not in MATH_TRANSPARENT and t not in MATH_SKIP and not self._in_annotation():
                    self.math.append(f"</{t}>")
            elif self._kind(t) or t in BLOCK_TEXT:
                self._flush()
                if len(self.ctx) > 1:
                    self.ctx.pop()
            if t == tag:
                break

    def _in_annotation(self):
        return any(t in MATH_SKIP for t, _ in self.stack)

    def handle_data(self, data):
        if self.skip:
            return
        if self.math is not None:
            if not any(t in MATH_SKIP for t, _ in self.stack):
                self.math.append(html.escape("".join(data.split()), quote=False))
            return
        self.buf.append(data)


def extract_blocks(html, skip_classes=DEFAULT_SKIP_CLASSES, skip_ids=DEFAULT_SKIP_IDS):
    """Ordered list of (type, level, text) content blocks."""
    p = _Blocks(skip_classes, skip_ids)
    p.feed(html)
    p.close()
    p._flush()
    return p.blocks


def _squash(text):
    return re.sub(r"\W+", "", text.casefold())


def compare_blocks(legacy, new, max_report=20):
    """legacy/new: block lists. Returns the per-file content comparison."""
    ca, cb = Counter(legacy), Counter(new)
    left_a, left_b = ca - cb, cb - ca             # unmatched on each side
    by_text_b = defaultdict(list)
    for (t, l, x), n in left_b.items():
        by_text_b[x].extend([(t, l)] * n)
    missing, retyped, accepted = [], [], []
    for (t, l, x), n in sorted(left_a.items(), key=lambda kv: legacy.index(kv[0])):
        for _ in range(n):
            if by_text_b.get(x):
                retyped.append({"text": x, "legacy": f"{t}{l or ''}",
                                "document": "{}{}".format(*[by_text_b[x].pop(0)][0])})
            elif (hit := accepted_loss(t, x)):
                accepted.append({"text": x, "class": hit[0], "reason": hit[1]})
            else:
                missing.append({"type": t, "level": l, "text": x})
    extra = [{"type": t, "level": l, "text": x}
             for x, ts in by_text_b.items() for (t, l) in ts]
    # order check over the blocks both sides have
    common = ca & cb
    sa = [b for b in legacy if common.get(b)]
    sb = [b for b in new if common.get(b)]
    kept = sum(m.size for m in SequenceMatcher(None, sa, sb, autojunk=False).get_matching_blocks())
    return {"legacy_blocks": len(legacy), "document_blocks": len(new),
            "matched": sum(common.values()), "missing": len(missing),
            "extra": len(extra), "retyped": len(retyped), "accepted": len(accepted),
            "out_of_order": len(sa) - kept,
            "missing_blocks": missing[:max_report], "extra_blocks": extra[:max_report],
            "retyped_blocks": retyped[:max_report],
            "accepted_blocks": accepted[:max_report]}


def content_conclusion(files, max_missing=0):
    if not files:
        return "no-html"
    if not sum(f.get("legacy_blocks", 0) for f in files):
        return "no-baseline"      # an empty legacy side proves nothing
    gone = sum(f.get("missing", 0) for f in files)
    return "content-parity" if gone <= max_missing else "content-missing"
