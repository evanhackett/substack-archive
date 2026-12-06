"""Synthetic Substack markup and API payloads, shaped like the real thing."""

import html
import json

CDN = "https://substackcdn.com/image/fetch/$s_!abcd!,w_1456,c_limit,f_auto,q_auto:good,fl_progressive:steep/"
S3 = "https%3A%2F%2Fsubstack-post-media.s3.amazonaws.com%2Fpublic%2Fimages%2F"
IMAGE_SRC = CDN + S3 + "aaaa_800x600.png"
IMAGE_FULL = "https://substackcdn.com/image/fetch/$s_!abcd!,f_auto,q_auto:good,fl_progressive:steep/" + S3 + "aaaa_800x600.png"


def data_attrs(value) -> str:
    return html.escape(json.dumps(value), quote=True)


def captioned_image(src=IMAGE_SRC, href=IMAGE_FULL, caption="A <em>fine</em> chart", alt="Chart"):
    """The scaffolding Substack wraps around every image."""
    return (
        '<div class="captioned-image-container"><figure>'
        '<a class="image-link image2 is-viewable-img" target="_blank" href="%s" data-component-name="Image2ToDOM">'
        '<div class="image2-inset"><picture>'
        '<source type="image/webp" srcset="%s 424w, %s 848w" sizes="100vw">'
        '<img src="%s" width="800" height="600" data-attrs="%s" class="sizing-normal" alt="%s" srcset="%s 424w" sizes="100vw" loading="lazy">'
        "</picture>"
        '<div class="image-link-expand"><div class="pencraft pc-display-flex pc-gap-8 pc-reset">'
        '<button tabindex="0" type="button" class="pencraft pc-reset restack-image"><svg viewBox="0 0 20 20"><g><path d="M1 1"></path></g></svg></button>'
        '<button tabindex="0" type="button" class="pencraft pc-reset view-image"><svg class="lucide"><polyline points="1 2"></polyline></svg></button>'
        "</div></div></div></a>"
        '<figcaption class="image-caption">%s</figcaption></figure></div>'
    ) % (href, src, src, src, data_attrs({"src": "x", "href": None}), alt, src, caption)


SUBSCRIBE_WIDGET = (
    '<div class="subscription-widget-wrap-editor" data-attrs="%s" data-component-name="SubscribeWidgetToDOM">'
    '<div class="subscription-widget show-subscribe"><div class="preamble"><p class="cta-caption">Join us</p></div>'
    '<form class="subscription-widget-subscribe"><input type="email" class="email-input" name="email">'
    '<input type="submit" class="button primary" value="Subscribe"><div class="fake-input-wrapper">'
    '<div class="fake-input"></div><div class="fake-button"></div></div></form></div></div>'
) % data_attrs({"url": "https://example.substack.com/subscribe?", "text": "Subscribe"})


def button(url, text):
    return '<p class="button-wrapper" data-attrs="%s" data-component-name="ButtonCreateButton"><a class="button primary" href="%s"><span>%s</span></a></p>' % (
        data_attrs({"url": url, "text": text, "action": None, "class": None}),
        html.escape(url),
        text,
    )


def embed(cls, attrs, tag="div", component=None, inner=""):
    component_attr = ' data-component-name="%s"' % component if component else ""
    return '<%s class="%s" data-attrs="%s"%s>%s</%s>' % (tag, cls, data_attrs(attrs), component_attr, inner, tag)


FOOTNOTE_ANCHOR = '<a class="footnote-anchor" data-component-name="FootnoteAnchorToDOM" id="footnote-anchor-1" href="#footnote-1" target="_self">1</a>'
FOOTNOTE = (
    '<div class="footnote" data-component-name="FootnoteToDOM">'
    '<a id="footnote-1" href="#footnote-anchor-1" class="footnote-number" contenteditable="false" target="_self">1</a>'
    '<div class="footnote-content"><p>The note, with a <a href="https://example.org/">link</a>.</p><p>Second paragraph.</p></div></div>'
)


def post(
    post_id=1,
    slug="hello-world",
    title="Hello World",
    date="2024-03-05T12:00:00.000Z",
    audience="everyone",
    body_html="<p>One two three four five six seven eight nine ten.</p>",
    wordcount=10,
    comment_count=0,
    **extra,
):
    """A post as returned by /api/v1/posts/<slug>."""
    data = {
        "id": post_id,
        "slug": slug,
        "title": title,
        "subtitle": "A subtitle",
        "post_date": date,
        "type": "newsletter",
        "audience": audience,
        "canonical_url": "https://example.substack.com/p/%s" % slug,
        "publication_id": 77,
        "wordcount": wordcount,
        "comment_count": comment_count,
        "podcast_url": None,
        "body_html": body_html,
        "publishedBylines": [
            {
                "name": "Ada Author",
                "publicationUsers": [
                    {"publication": {"id": 5, "name": "Some Other Blog"}},
                    {"publication": {"id": 77, "name": "The Example Letter"}},
                ],
            }
        ],
    }
    data.update(extra)
    return data


def listing(full_post: dict) -> dict:
    """The same post as it appears in /api/v1/archive: metadata only."""
    item = dict(full_post)
    item["body_html"] = None
    return item


COMMENTS = [
    {
        "id": 1,
        "name": "Reader One",
        "date": "2024-03-05T13:00:00.000Z",
        "body": "First line\nsecond line\n\nSee https://example.org/page. *not emphasis*",
        "deleted": False,
        "children": [
            {"id": 2, "name": "Ada Author", "date": "2024-03-05T14:00:00.000Z", "body": "A reply <b>", "children": []},
            {"id": 3, "name": None, "date": "2024-03-06T14:00:00.000Z", "body": None, "deleted": True, "children": []},
        ],
    },
    {"id": 4, "name": "Reader Two", "date": "2024-03-07T09:00:00.000Z", "body": "1. looks like a list", "children": []},
]
