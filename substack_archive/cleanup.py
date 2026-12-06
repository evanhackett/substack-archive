"""Turn Substack's ``body_html`` into plain, portable HTML.

Substack post bodies are written for its own web app: images are wrapped in
responsive ``<picture>`` scaffolding with overlay buttons, many embeds are
empty placeholders whose content lives in a JSON ``data-attrs`` attribute
(filled in by JavaScript on the live site), and subscribe/share widgets are
sprinkled throughout. :func:`clean` rewrites a parsed body in place so that
it reads correctly with no scripts and no Substack stylesheet.
"""

from __future__ import annotations

import json
from urllib.parse import urljoin, urlparse

from .dom import Element, Text

KEEP_ATTRS = frozenset(
    "href src alt title id width height colspan rowspan start lang datetime".split()
)
# Classes the archive's own stylesheet and the Markdown converter rely on.
KEEP_CLASSES = frozenset(
    "footnote footnote-anchor footnote-number footnote-content pullquote embed tweet gallery math".split()
)
DROP_TAGS = frozenset("script style noscript form input button svg source".split())
DROP_CLASSES = (
    "subscription-widget-wrap",
    "subscription-widget-wrap-editor",
    "subscription-widget",
    "image-link-expand",
)
INLINE_TAGS = frozenset(
    "a abbr b br cite code del em i img kbd mark q s small span strike strong sub sup u".split()
)
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg")
# Call-to-action buttons that mean nothing in an offline copy.
CTA_URL_MARKERS = ("/subscribe", "action=share", "/leaderboard")


def clean(root: Element, post_url: str) -> Element:
    """Rewrite ``root`` in place and return it. ``post_url`` resolves relative links."""
    _expand_embeds(root, post_url)
    _rewrite_buttons(root)
    for el in root.find_all():
        if el.tag in DROP_TAGS or el.has_class(*DROP_CLASSES):
            el.remove()
    _simplify_images(root)
    _absolutise_links(root, post_url)
    _strip_attributes(root)
    _flatten_wrappers(root)
    return root


def image_urls(root: Element) -> list[str]:
    """Remote image URLs in document order, without duplicates."""
    seen: dict[str, None] = {}
    for img in root.find_all("img"):
        src = img.get("src", "")
        if src.startswith(("http://", "https://")):
            seen.setdefault(src)
    return list(seen)


def rewrite_images(root: Element, local_paths: dict[str, str]) -> None:
    """Point each image that was downloaded at its local copy."""
    for img in root.find_all("img"):
        local = local_paths.get(img.get("src", ""))
        if local:
            img.attrs["src"] = local


# -- embeds -----------------------------------------------------------------


def _data_attrs(el: Element) -> dict:
    try:
        value = json.loads(el.get("data-attrs") or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _embed_link(url: str, label: str) -> Element:
    return Element("p", {"class": "embed"}, [Element("a", {"href": url}, [label])])


def _tweet(data: dict) -> Element | None:
    url, text = data.get("url"), data.get("full_text")
    if not (url and text):
        return None
    body = Element("p")
    for i, line in enumerate(text.split("\n")):
        if i:
            body.append(Element("br"))
        body.append(line)
    author = data.get("name") or ""
    if data.get("username"):
        author = ("%s (@%s)" % (author, data["username"])).strip()
    credit = Element("p", {}, ["— %s · " % author if author else "— "])
    credit.append(Element("a", {"href": url}, [(data.get("date") or "")[:10] or "source"]))
    return Element("blockquote", {"class": "embed tweet"}, [body, credit])


def _gallery(data: dict) -> Element | None:
    gallery = data.get("gallery") or {}
    sources = [i.get("src") for i in gallery.get("images") or [] if isinstance(i, dict) and i.get("src")]
    if not sources:
        return None
    figure = Element("figure", {"class": "gallery"})
    for src in sources:
        figure.append(Element("img", {"src": src, "alt": gallery.get("alt") or ""}))
    if gallery.get("caption"):
        figure.append(Element("figcaption", {}, [gallery["caption"]]))
    return figure


def _post_card(data: dict) -> Element | None:
    url, title = data.get("canonical_url") or data.get("url"), data.get("title")
    if not (url and title):
        return None
    card = _embed_link(url, title)
    if data.get("publication_name"):
        card.append(" — %s" % data["publication_name"])
    return card


def _expand_embeds(root: Element, post_url: str) -> None:
    for el in root.find_all():
        if el.parent is None:
            continue
        data = _data_attrs(el)
        new: Element | Text | None = None
        handled = True
        if el.has_class("mention-wrap"):
            name = data.get("name") or el.text_content()
            new = Element("a", {"href": data["url"]}, [name]) if data.get("url") else Text(name)
        elif el.has_class("twitter-embed", "tweet"):
            new = _tweet(data)
        elif el.has_class("image-gallery-embed"):
            new = _gallery(data)
        elif el.has_class("digest-post-embed", "embedded-post-wrap"):
            new = _post_card(data)
        elif el.has_class("youtube-wrap") and data.get("videoId"):
            url = "https://www.youtube.com/watch?v=%s" % data["videoId"]
            new = _embed_link(url, "YouTube video: %s" % url)
        elif el.has_class("native-video-embed", "native-audio-embed"):
            kind = "Video" if el.has_class("native-video-embed") else "Audio"
            new = _embed_link(post_url, "%s: available in the original post" % kind)
        elif el.has_class("latex-rendered") and data.get("persistentExpression"):
            new = Element("pre", {"class": "math"}, [data["persistentExpression"]])
        elif el.tag == "iframe" and el.get("src"):
            src = urljoin(post_url, el.get("src"))
            new = _embed_link(src, "Embedded content: %s" % src)
        else:
            handled = False

        if new is not None:
            el.replace_with(new)
        elif (handled or el.tag == "div") and el.get("data-attrs") and el.is_blank():
            # An empty placeholder we cannot render: keep a link if it names one, else drop it.
            url = data.get("url") or data.get("canonical_url")
            if isinstance(url, str) and url.startswith("http"):
                el.replace_with(_embed_link(url, "Embedded content: %s" % url))
            else:
                el.remove()


def _rewrite_buttons(root: Element) -> None:
    for el in root.find_all(cls="button-wrapper"):
        link = el.find("a")
        href = (link.get("href") if link else None) or _data_attrs(el).get("url") or ""
        label = (link.text_content() if link else "") or _data_attrs(el).get("text") or href
        path = urlparse(href).path.rstrip("/")
        if not href or any(m in href for m in CTA_URL_MARKERS) or path.endswith("/comments"):
            el.remove()
        else:
            el.replace_with(Element("p", {}, [Element("a", {"href": href}, [label.strip()])]))


# -- images -----------------------------------------------------------------


def _is_image_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.netloc.endswith("substackcdn.com")
        or parsed.netloc.endswith(".s3.amazonaws.com")
        or parsed.path.lower().endswith(IMAGE_SUFFIXES)
    )


def _simplify_images(root: Element) -> None:
    for picture in root.find_all("picture"):
        img = picture.find("img")
        if img is None:
            picture.remove()
        else:
            picture.replace_with(img)
    for link in root.find_all("a", cls="image-link"):
        img = link.find("img")
        if img is None:
            link.remove()
        elif _is_image_url(link.get("href", "")):
            link.replace_with(img)  # the link only opened the image itself
        else:
            link.set_children([img])
    for wrapper in root.find_all("div", cls="captioned-image-container"):
        wrapper.unwrap()


# -- generic tidying --------------------------------------------------------


def _absolutise_links(root: Element, post_url: str) -> None:
    for el in root.find_all():
        for name in ("href", "src"):
            value = el.get(name)
            if value and value.strip().lower().startswith("javascript:"):
                del el.attrs[name]  # archived pages are opened from disk; never keep script URLs
            elif value and not value.startswith("#"):
                # urljoin leaves absolute URLs (and mailto:, data:, ...) untouched.
                el.attrs[name] = urljoin(post_url, value)


def _strip_attributes(root: Element) -> None:
    for el in root.find_all():
        kept = {k: v for k, v in el.attrs.items() if k in KEEP_ATTRS}
        classes = [c for c in el.classes if c in KEEP_CLASSES or c.startswith("language-")]
        if classes:
            kept["class"] = " ".join(classes)
        el.attrs = kept


def _has_inline_content(el: Element) -> bool:
    for child in el.children:
        if isinstance(child, Text):
            if child.text.strip():
                return True
        elif child.tag in INLINE_TAGS:
            return True
    return False


def _flatten_wrappers(root: Element) -> None:
    # Reverse document order visits descendants before their ancestors.
    for el in reversed(root.find_all()):
        if el.parent is None:
            continue
        if el.tag == "span" and not el.attrs:
            el.unwrap()
        elif el.tag == "div" and "class" not in el.attrs:
            if el.is_blank():
                el.remove()
            elif _has_inline_content(el) and el.parent.tag not in INLINE_TAGS | {"p"}:
                el.tag = "p"
            else:
                el.unwrap()
        elif el.tag == "p" and el.is_blank():
            el.remove()
