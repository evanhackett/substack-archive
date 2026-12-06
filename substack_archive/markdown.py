"""Convert a cleaned post body (see :mod:`cleanup`) to Markdown.

Output targets CommonMark plus the widely supported extensions for footnotes
(``[^1]``), strikethrough, tables and ``$$`` math, which is what GitHub,
Obsidian and Pandoc all read.
"""

from __future__ import annotations

import re
from typing import Iterator

from .dom import Element, Node, Text

BLOCK_TAGS = frozenset(
    "address article aside blockquote details div dl figure footer h1 h2 h3 h4 h5 h6 header hr "
    "li main nav ol p pre section table ul".split()
)
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
EMPHASIS = {"em": "*", "i": "*", "cite": "*", "strong": "**", "b": "**", "s": "~~", "del": "~~", "strike": "~~"}
# Characters that always need escaping, plus "&" where it would start an entity.
_ESCAPE = re.compile(r"([\\`*_\[\]<]|&(?=#?\w+;))")
# Text that would be read as block syntax if it began a line.
_LINE_START = re.compile(r"^(#{1,6}(?=\s|$)|[-+](?=\s|$)|-(?=[-\s]*$)|>|\d+(?=[.)](\s|$)))")
_WHITESPACE = re.compile(r"\s+")
HARD_BREAK = "\\\n"


def to_markdown(root: Element) -> str:
    return "\n\n".join(_blocks(root.children)) + "\n"


def escape(text: str) -> str:
    return _ESCAPE.sub(r"\\\1", text)


def plain_text(text: str) -> str:
    """Render plain text (e.g. a comment) as Markdown that displays it literally.

    Blank lines separate paragraphs; single newlines become hard line breaks.
    """
    paragraphs = []
    for chunk in re.split(r"\n\s*\n", text.strip()):
        lines = [_escape_line_start(escape(line.strip())) for line in chunk.split("\n") if line.strip()]
        if lines:
            paragraphs.append(HARD_BREAK.join(lines))
    return "\n\n".join(paragraphs)


def indent(text: str, width: int) -> str:
    """Indent every non-empty line, as needed for content nested in a list item."""
    pad = " " * width
    return "\n".join(pad + line if line else "" for line in text.split("\n"))


# -- blocks -----------------------------------------------------------------


def _tagged_blocks(nodes: list[Node]) -> Iterator[tuple[str, str]]:
    """Render sibling nodes as ``(source tag, markdown block)`` pairs.

    Consecutive inline nodes (bare text, links, emphasis...) form an implicit
    paragraph, reported with the tag ``p``.
    """
    run: list[Node] = []
    for node in nodes:
        if isinstance(node, Element) and node.tag in BLOCK_TAGS:
            if run:
                text = _paragraph(run)
                if text:
                    yield "p", text
                run = []
            for block in _block(node):
                if block:
                    yield node.tag, block
        else:
            run.append(node)
    if run:
        text = _paragraph(run)
        if text:
            yield "p", text


def _blocks(nodes: list[Node]) -> list[str]:
    return [block for _, block in _tagged_blocks(nodes)]


def _escape_line_start(line: str) -> str:
    match = _LINE_START.match(line)
    if not match:
        return line
    marker = match.group(1)
    if marker.isdigit():
        return marker + "\\" + line[len(marker) :]  # "1. x" -> "1\. x"
    return "\\" + line


def _paragraph(nodes: list[Node]) -> str:
    text = _inline_all(nodes).strip()
    return "\n".join(_escape_line_start(line.lstrip()) for line in text.split("\n"))


def _block(el: Element) -> list[str]:
    tag = el.tag
    if tag == "p":
        return [_paragraph(el.children)]
    if tag in HEADINGS:
        text = _inline_all(el.children).strip().replace(HARD_BREAK, " ")
        return ["%s %s" % ("#" * HEADINGS[tag], text)] if text else []
    if tag == "hr":
        return ["---"]
    if tag == "blockquote":
        return [_prefix("\n\n".join(_blocks(el.children)), "> ")]
    if tag in ("ul", "ol"):
        return [_list(el)]
    if tag == "pre":
        return [_math(el) if el.has_class("math") else _code_block(el)]
    if tag == "figure":
        return _figure(el)
    if tag == "table":
        return [_table(el)]
    if tag == "div" and el.has_class("footnote"):
        return [_footnote(el)]
    return _blocks(el.children)  # unknown container: just its contents


def _prefix(text: str, prefix: str) -> str:
    bare = prefix.rstrip()
    return "\n".join(prefix + line if line else bare for line in text.split("\n"))


def _list(el: Element) -> str:
    ordered = el.tag == "ol"
    try:
        number = int(el.get("start") or 1)
    except ValueError:
        number = 1
    items = []
    for li in el.children:
        if not (isinstance(li, Element) and li.tag == "li"):
            continue
        marker = "%d. " % number if ordered else "- "
        number += 1
        body = ""
        for tag, block in _tagged_blocks(li.children):
            if body:
                # Keep a nested list tight against its parent item; separate anything else.
                body += "\n" if tag in ("ul", "ol") else "\n\n"
            body += block
        items.append((marker + indent(body, len(marker))[len(marker) :]).rstrip())
    return "\n".join(items)


def _code_block(el: Element) -> str:
    code = el.find("code")
    language = ""
    for cls in (code.classes if code else []) + el.classes:
        if cls.startswith("language-"):
            language = cls[len("language-") :]
            break
    text = el.text_content().strip("\n")
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return "%s%s\n%s\n%s" % (fence, language, text, fence)


def _math(el: Element) -> str:
    return "$$\n%s\n$$" % el.text_content().strip()


def _figure(el: Element) -> list[str]:
    out = []
    for img in el.find_all("img"):
        image = _image(img)
        link = img.parent
        if link is not None and link.tag == "a" and link.get("href"):
            image = "[%s](%s)" % (image, _destination(link.get("href")))
        out.append(image)
    caption = el.find("figcaption")
    if caption is not None:
        text = _inline_all(caption.children).strip().replace(HARD_BREAK, " ")
        if text:
            # Italicise captions unless they carry their own emphasis markers.
            out.append(text if re.search(r"(?<!\\)[*_]", text) else "*%s*" % text)
    return out


def _table(el: Element) -> str:
    rows = []
    for tr in el.find_all("tr"):
        cells = [c for c in tr.children if isinstance(c, Element) and c.tag in ("td", "th")]
        if cells:
            rows.append([_table_cell(c) for c in cells])
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def _table_cell(cell: Element) -> str:
    text = _inline_all(cell.children).strip()
    return text.replace("|", "\\|").replace(HARD_BREAK, "<br>").replace("\n", " ")


def _footnote(el: Element) -> str:
    number = el.find(cls="footnote-number")
    content = el.find(cls="footnote-content")
    label = number.text_content().strip() if number is not None else "?"
    source = content.children if content is not None else [c for c in el.children if c is not number]
    body = "\n\n".join(_blocks(source))
    marker = "[^%s]: " % label
    return (marker + indent(body, 4)[4:]).rstrip()


# -- inline -----------------------------------------------------------------


def _emphasis_marker(node: Node) -> str | None:
    return EMPHASIS.get(node.tag) if isinstance(node, Element) else None


def _inline_all(nodes: list[Node]) -> str:
    out = []
    i = 0
    while i < len(nodes):
        marker = _emphasis_marker(nodes[i])
        if marker is None:
            out.append(_inline(nodes[i]))
            i += 1
            continue
        # Editors often emit <strong>a</strong><strong>b</strong>; rendered separately that
        # would be "**a****b**", which Markdown misreads. Merge the run into one span.
        inner = ""
        while i < len(nodes) and _emphasis_marker(nodes[i]) == marker:
            inner += _inline_all(nodes[i].children)
            i += 1
        out.append(_wrap(marker, inner, marker))
    return "".join(out)


def _wrap(before: str, inner: str, after: str) -> str:
    """Surround text with markers, keeping its outer whitespace outside them.

    ``*word *`` is not emphasis in Markdown; ``*word* `` is.
    """
    core = inner.strip()
    if not core:
        return inner
    lead = inner[: len(inner) - len(inner.lstrip())]
    trail = inner[len(inner.rstrip()) :]
    return "".join((lead, before, core, after, trail))


def _destination(url: str) -> str:
    return "<%s>" % url if re.search(r"[\s()]", url) else url


def _image(el: Element) -> str:
    alt = _WHITESPACE.sub(" ", el.get("alt") or "").strip()
    return "![%s](%s)" % (escape(alt), _destination(el.get("src", "")))


def _code_span(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    ticks = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return "".join((ticks, pad, text, pad, ticks))


def _inline(node: Node) -> str:
    if isinstance(node, Text):
        return escape(_WHITESPACE.sub(" ", node.text))
    tag = node.tag
    if tag == "br":
        return HARD_BREAK
    if tag == "img":
        return _image(node)
    if tag == "code":
        return _code_span(node.text_content())
    if tag == "a" and node.has_class("footnote-anchor"):
        return "[^%s]" % node.text_content().strip()
    inner = _inline_all(node.children)
    if tag == "a":
        href = node.get("href")
        return _wrap("[", inner, "](%s)" % _destination(href)) if href else inner
    if tag in ("sup", "sub"):
        return _wrap("<%s>" % tag, inner, "</%s>" % tag)
    return inner  # span, block elements nested inline, anything unknown
