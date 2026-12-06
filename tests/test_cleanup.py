import unittest

from substack_archive import cleanup
from substack_archive.dom import parse, to_html

from . import fixtures as fx

POST_URL = "https://example.substack.com/p/hello-world"


def clean(markup: str) -> str:
    return to_html(cleanup.clean(parse(markup), POST_URL))


class Images(unittest.TestCase):
    def test_image_scaffolding_reduces_to_figure_img_caption(self):
        self.assertEqual(
            clean(fx.captioned_image()),
            '<figure><img src="%s" width="800" height="600" alt="Chart">'
            "<figcaption>A <em>fine</em> chart</figcaption></figure>" % fx.IMAGE_SRC.replace("&", "&amp;"),
        )

    def test_image_linking_elsewhere_keeps_its_link(self):
        out = clean(fx.captioned_image(href="https://example.org/report"))
        self.assertIn('<a href="https://example.org/report"><img src=', out)
        self.assertNotIn("button", out)

    def test_image_urls_are_unique_and_ordered_then_rewritten(self):
        other = fx.IMAGE_SRC.replace("aaaa", "bbbb")
        root = cleanup.clean(
            parse(fx.captioned_image() + fx.captioned_image(src=other) + fx.captioned_image() + '<img src="data:image/png;base64,AA">'),
            POST_URL,
        )
        self.assertEqual(cleanup.image_urls(root), [fx.IMAGE_SRC, other])
        cleanup.rewrite_images(root, {fx.IMAGE_SRC: "../images/p/a.png"})  # the other download "failed"
        self.assertEqual(
            [img.get("src") for img in root.find_all("img")],
            ["../images/p/a.png", other, "../images/p/a.png", "data:image/png;base64,AA"],
        )


class Widgets(unittest.TestCase):
    def test_subscribe_widget_disappears_entirely(self):
        self.assertEqual(clean("<p>before</p>" + fx.SUBSCRIBE_WIDGET + "<p>after</p>"), "<p>before</p><p>after</p>")

    def test_call_to_action_buttons_are_dropped_but_real_links_stay(self):
        markup = (
            fx.button("https://example.substack.com/subscribe?", "Subscribe now")
            + fx.button("https://example.substack.com/p/hello-world?utm_source=substack&action=share", "Share")
            + fx.button("https://example.substack.com/p/hello-world/comments", "Leave a comment")
            + fx.button("https://shop.example.org/book", "Preorder")
        )
        self.assertEqual(clean(markup), '<p><a href="https://shop.example.org/book">Preorder</a></p>')


class Embeds(unittest.TestCase):
    def test_mention_placeholder_becomes_the_name(self):
        mention = fx.embed("mention-wrap", {"name": "Grace Hopper", "id": 9, "url": None}, tag="span", component="MentionToDOM")
        self.assertEqual(clean("<p>Thanks to %s, as ever.</p>" % mention), "<p>Thanks to Grace Hopper, as ever.</p>")

    def test_tweet_placeholder_becomes_a_quote_with_attribution(self):
        tweet = fx.embed(
            "twitter-embed",
            {"url": "https://x.com/someone/status/1", "full_text": "line one\nline <two>", "username": "someone", "name": "Some One", "date": "2024-03-01T10:00:00.000Z"},
            component="Twitter2ToDOM",
        )
        self.assertEqual(
            clean(tweet),
            '<blockquote class="embed tweet"><p>line one<br>line &lt;two&gt;</p>'
            '<p>— Some One (@someone) · <a href="https://x.com/someone/status/1">2024-03-01</a></p></blockquote>',
        )

    def test_gallery_placeholder_becomes_images(self):
        gallery = fx.embed(
            "image-gallery-embed",
            {"gallery": {"images": [{"type": "image/png", "src": "https://img.example/1.png"}, {"src": "https://img.example/2.png"}], "caption": "Two views", "alt": ""}},
        )
        self.assertEqual(
            clean(gallery),
            '<figure class="gallery"><img src="https://img.example/1.png" alt=""><img src="https://img.example/2.png" alt="">'
            "<figcaption>Two views</figcaption></figure>",
        )

    def test_embedded_post_card_becomes_a_titled_link(self):
        card = fx.embed("digest-post-embed", {"title": "An Earlier Post", "canonical_url": "https://other.example/p/earlier", "publication_name": "Other Letter"})
        self.assertEqual(clean(card), '<p class="embed"><a href="https://other.example/p/earlier">An Earlier Post</a> — Other Letter</p>')

    def test_youtube_and_other_iframes_become_links(self):
        youtube = fx.embed(
            "youtube-wrap", {"videoId": "abc123"}, component="Youtube2ToDOM",
            inner='<div class="youtube-inner"><iframe src="https://www.youtube-nocookie.com/embed/abc123?rel=0"></iframe></div>',
        )  # fmt: skip
        self.assertEqual(
            clean(youtube + '<iframe src="//player.example/v/1"></iframe>'),
            '<p class="embed"><a href="https://www.youtube.com/watch?v=abc123">YouTube video: https://www.youtube.com/watch?v=abc123</a></p>'
            '<p class="embed"><a href="https://player.example/v/1">Embedded content: https://player.example/v/1</a></p>',
        )

    def test_native_video_points_back_to_the_post(self):
        video = fx.embed("native-video-embed", {"mediaUploadId": "u-1", "duration": None}, component="VideoPlaceholder")
        self.assertEqual(clean(video), '<p class="embed"><a href="%s">Video: available in the original post</a></p>' % POST_URL)

    def test_latex_placeholder_keeps_the_expression(self):
        self.assertEqual(clean(fx.embed("latex-rendered", {"persistentExpression": "e^{i\\pi} + 1 = 0"})), '<pre class="math">e^{i\\pi} + 1 = 0</pre>')

    def test_unknown_empty_placeholder_keeps_a_link_or_vanishes(self):
        with_url = fx.embed("mystery-embed", {"url": "https://example.org/thing"})
        without = fx.embed("other-embed", {"nodeId": "n1"})
        self.assertEqual(clean("<p>a</p>" + with_url + without), '<p>a</p><p class="embed"><a href="https://example.org/thing">Embedded content: https://example.org/thing</a></p>')

    def test_malformed_data_attrs_do_not_break_cleaning(self):
        self.assertEqual(clean('<div class="twitter-embed" data-attrs="{not json"></div><p>ok</p>'), "<p>ok</p>")


class Tidying(unittest.TestCase):
    def test_footnotes_keep_ids_and_marker_classes(self):
        out = clean("<p>Claim.%s</p>%s" % (fx.FOOTNOTE_ANCHOR, fx.FOOTNOTE))
        self.assertIn('<a id="footnote-anchor-1" href="#footnote-1" class="footnote-anchor">1</a>', out)
        self.assertIn('<div class="footnote"><a id="footnote-1" href="#footnote-anchor-1" class="footnote-number">1</a><div class="footnote-content"><p>The note', out)

    def test_wrapper_divs_and_spans_are_flattened(self):
        self.assertEqual(clean("<div><hr></div><div><span>loose <em>text</em></span></div><p></p><div> </div>"), "<hr><p>loose <em>text</em></p>")

    def test_relative_links_are_made_absolute_and_script_urls_removed(self):
        self.assertEqual(
            clean('<p><a href="/p/other" target="_blank" rel="x" onclick="evil()">a</a><a href="#top">b</a><a href="JavaScript:alert(1)">c</a><a href="mailto:x@example.org">d</a></p>'),
            '<p><a href="https://example.substack.com/p/other">a</a><a href="#top">b</a><a>c</a><a href="mailto:x@example.org">d</a></p>',
        )

    def test_scripts_styles_and_presentation_attributes_are_stripped(self):
        self.assertEqual(
            clean('<script>x()</script><style>p{}</style><h2 class="header-anchor-post" id="sec" style="color:red">Title</h2><pre><code class="language-python extra">x = 1</code></pre>'),
            '<h2 id="sec">Title</h2><pre><code class="language-python">x = 1</code></pre>',
        )

    def test_empty_body(self):
        self.assertEqual(clean(""), "")


if __name__ == "__main__":
    unittest.main()
