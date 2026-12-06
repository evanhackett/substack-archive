import unittest

from substack_archive import cleanup, markdown
from substack_archive.dom import parse

from . import fixtures as fx


def md(markup: str) -> str:
    return markdown.to_markdown(parse(markup))


def cleaned_md(markup: str) -> str:
    return markdown.to_markdown(cleanup.clean(parse(markup), "https://example.substack.com/p/x"))


class Blocks(unittest.TestCase):
    def test_paragraphs_headings_and_rules(self):
        self.assertEqual(md("<h2>Title</h2><p>One.</p><hr><p>Two.</p>"), "## Title\n\nOne.\n\n---\n\nTwo.\n")

    def test_blockquote_with_two_paragraphs(self):
        self.assertEqual(md("<blockquote><p>a</p><p>b</p></blockquote>"), "> a\n>\n> b\n")

    def test_tight_list_with_nested_list(self):
        markup = "<ul><li><p>one</p></li><li><p>two</p><ul><li><p>inner</p></li></ul></li></ul>"
        self.assertEqual(md(markup), "- one\n- two\n  - inner\n")

    def test_ordered_list_honours_start_and_indents_continuations(self):
        markup = '<ol start="9"><li><p>nine</p><p>more</p></li><li><p>ten</p></li></ol>'
        self.assertEqual(md(markup), "9. nine\n\n   more\n10. ten\n")

    def test_code_block_keeps_content_verbatim_with_language(self):
        markup = '<pre><code class="language-python">def f(a_b):\n    return "*" + a_b  # &lt;ok&gt;\n</code></pre>'
        self.assertEqual(md(markup), '```python\ndef f(a_b):\n    return "*" + a_b  # <ok>\n```\n')

    def test_code_block_fence_grows_past_backticks_inside(self):
        self.assertEqual(md("<pre>```\nx\n```</pre>"), "````\n```\nx\n```\n````\n")

    def test_table(self):
        markup = "<table><tr><th>a</th><th>b|c</th></tr><tr><td>1</td></tr></table>"
        self.assertEqual(md(markup), "| a | b\\|c |\n| --- | --- |\n| 1 |  |\n")

    def test_loose_inline_content_forms_a_paragraph(self):
        self.assertEqual(md("loose <em>text</em><p>para</p>tail"), "loose *text*\n\npara\n\ntail\n")

    def test_empty_input(self):
        self.assertEqual(md(""), "\n")


class Inline(unittest.TestCase):
    def test_emphasis_keeps_whitespace_outside_the_markers(self):
        self.assertEqual(md("<p>a<em> b </em>c <strong>d</strong> <s>e</s> <em> </em>f</p>"), "a *b* c **d** ~~e~~  f\n")

    def test_adjacent_runs_of_the_same_emphasis_merge(self):
        self.assertEqual(md("<p><strong>a</strong><strong> b</strong><b>c</b> <strong>d</strong><em>e</em><i>f</i></p>"), "**a bc** **d***ef*\n")

    def test_links_images_and_code(self):
        markup = '<p><a href="https://example.org/a_(b)">text</a> <img src="i.png" alt="An [alt]"> <code>a*b`c</code></p>'
        self.assertEqual(md(markup), "[text](<https://example.org/a_(b)>) ![An \\[alt\\]](i.png) ``a*b`c``\n")

    def test_line_breaks_and_whitespace_collapse(self):
        self.assertEqual(md("<p>one\n   two<br>three</p>"), "one two\\\nthree\n")

    def test_special_characters_are_escaped(self):
        self.assertEqual(md("<p>2 * 3 &lt; 7, snake_case, [x], `tick`, a\\b, &amp;amp; AT&amp;T</p>"), "2 \\* 3 \\< 7, snake\\_case, \\[x\\], \\`tick\\`, a\\\\b, \\&amp; AT&T\n")

    def test_text_that_looks_like_block_syntax_is_escaped(self):
        self.assertEqual(md("<p># not a heading</p><p>1. not a list</p><p>- nor this<br>+ or this</p><p>&gt; quote?</p><p>---</p>"),
                         "\\# not a heading\n\n1\\. not a list\n\n\\- nor this\\\n\\+ or this\n\n\\> quote?\n\n\\---\n")  # fmt: skip
        self.assertEqual(md("<p>#hashtag and 3.14 and -5</p>"), "#hashtag and 3.14 and -5\n")

    def test_superscript_passes_through_as_html(self):
        self.assertEqual(md("<p>x<sup>2</sup></p>"), "x<sup>2</sup>\n")


class SubstackConstructs(unittest.TestCase):
    def test_image_with_caption(self):
        self.assertEqual(cleaned_md(fx.captioned_image(caption="Plain caption")), "![Chart](%s)\n\n*Plain caption*\n" % fx.IMAGE_SRC)

    def test_caption_with_its_own_emphasis_is_not_double_wrapped(self):
        self.assertTrue(cleaned_md(fx.captioned_image()).endswith("\n\nA *fine* chart\n"))

    def test_linked_image(self):
        out = cleaned_md(fx.captioned_image(href="https://example.org/report", caption=""))
        self.assertEqual(out, "[![Chart](%s)](https://example.org/report)\n" % fx.IMAGE_SRC)

    def test_footnotes_become_markdown_footnotes(self):
        out = cleaned_md("<p>Claim.%s</p>%s" % (fx.FOOTNOTE_ANCHOR, fx.FOOTNOTE))
        self.assertEqual(out, "Claim.[^1]\n\n[^1]: The note, with a [link](https://example.org/).\n\n    Second paragraph.\n")

    def test_math_and_tweet(self):
        out = cleaned_md(
            fx.embed("latex-rendered", {"persistentExpression": "a_1 * b"})
            + fx.embed("twitter-embed", {"url": "https://x.com/u/status/1", "full_text": "hi\nthere", "username": "u", "name": "U", "date": "2024-03-01T00:00:00Z"})
        )
        self.assertEqual(out, "$$\na_1 * b\n$$\n\n> hi\\\n> there\n>\n> — U (@u) · [2024-03-01](https://x.com/u/status/1)\n")


class PlainText(unittest.TestCase):
    def test_plain_text_is_rendered_literally(self):
        self.assertEqual(markdown.plain_text("  # hi *there*\nline two\n\n\n1. item  "), "\\# hi \\*there\\*\\\nline two\n\n1\\. item")

    def test_indent_skips_blank_lines(self):
        self.assertEqual(markdown.indent("a\n\nb", 2), "  a\n\n  b")


if __name__ == "__main__":
    unittest.main()
