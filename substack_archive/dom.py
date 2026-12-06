"""A minimal HTML tree: just enough to rewrite Substack post bodies.

The standard library can tokenise HTML (``html.parser``) but has no tree for
it, so this builds one. It assumes reasonably well-formed input, which holds
for Substack's ``body_html`` because that is itself serialised from a DOM.
Unmatched end tags are ignored and unclosed elements are closed at the end.
"""

from __future__ import annotations

import html
from html.parser import HTMLParser
from typing import Iterable, Iterator, Union

VOID_TAGS = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)


class Text:
    __slots__ = ("text", "parent")

    def __init__(self, text: str):
        self.text = text
        self.parent: Element | None = None

    def remove(self) -> None:
        _detach(self)


class Element:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs=None, children: Iterable["Node | str"] = ()):
        self.tag = tag
        self.attrs: dict[str, str] = {k: ("" if v is None else v) for k, v in dict(attrs or {}).items()}
        self.children: list[Node] = []
        self.parent: Element | None = None
        for child in children:
            self.append(child)

    # -- construction -----------------------------------------------------

    def append(self, node: "Node | str") -> "Node":
        if isinstance(node, str):
            node = Text(node)
        node.parent = self
        self.children.append(node)
        return node

    # -- queries ----------------------------------------------------------

    def get(self, name: str, default: str | None = None) -> str | None:
        return self.attrs.get(name, default)

    @property
    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()

    def has_class(self, *names: str) -> bool:
        classes = self.classes
        return any(name in classes for name in names)

    def iter(self) -> Iterator["Element"]:
        """Descendant elements in document order (not including self)."""
        for child in list(self.children):
            if isinstance(child, Element):
                yield child
                yield from child.iter()

    def find_all(self, tag: str | None = None, cls: str | None = None) -> list["Element"]:
        """Matching descendants as a list, so callers may mutate the tree while looping."""
        return [
            el
            for el in self.iter()
            if (tag is None or el.tag == tag) and (cls is None or el.has_class(cls))
        ]

    def find(self, tag: str | None = None, cls: str | None = None) -> "Element | None":
        for el in self.iter():
            if (tag is None or el.tag == tag) and (cls is None or el.has_class(cls)):
                return el
        return None

    def text_content(self) -> str:
        parts = []
        for child in self.children:
            parts.append(child.text if isinstance(child, Text) else child.text_content())
        return "".join(parts)

    def is_blank(self) -> bool:
        """True if there is nothing visible inside: no text and no elements."""
        return all(isinstance(c, Text) and not c.text.strip() for c in self.children)

    # -- mutation ---------------------------------------------------------

    def remove(self) -> None:
        _detach(self)

    def replace_with(self, *nodes: "Node | str") -> None:
        parent = self.parent
        if parent is None:
            return
        replacements = [Text(n) if isinstance(n, str) else n for n in nodes]
        for node in replacements:
            if node is not self:
                _detach(node)  # a replacement may come from elsewhere in the tree
        index = _index_in_parent(self)
        for node in replacements:
            node.parent = parent
        parent.children[index : index + 1] = replacements
        if self not in replacements:
            self.parent = None

    def unwrap(self) -> None:
        """Replace this element with its children."""
        children = list(self.children)
        self.children = []
        for child in children:
            child.parent = None
        self.replace_with(*children)

    def set_children(self, nodes: Iterable["Node | str"]) -> None:
        for child in self.children:
            child.parent = None
        self.children = []
        for node in nodes:
            if not isinstance(node, str) and node.parent is not None:
                _detach(node)
            self.append(node)


Node = Union[Element, Text]


def _index_in_parent(node: Node) -> int:
    for i, sibling in enumerate(node.parent.children):
        if sibling is node:
            return i
    raise ValueError("node is not among its parent's children")


def _detach(node: Node) -> None:
    if node.parent is not None:
        del node.parent.children[_index_in_parent(node)]
        node.parent = None


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Element("#root")
        self._stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = self._stack[-1].append(Element(tag, attrs))
        if tag not in VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._stack[-1].append(Element(tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i].tag == tag:
                del self._stack[i:]
                return

    def handle_data(self, data):
        if data:
            self._stack[-1].append(Text(data))


def parse(markup: str) -> Element:
    """Parse an HTML fragment into a tree under a synthetic ``#root`` element."""
    builder = _TreeBuilder()
    builder.feed(markup or "")
    builder.close()
    return builder.root


def to_html(node: Node) -> str:
    """Serialise a node. The synthetic root serialises as just its children."""
    if isinstance(node, Text):
        return html.escape(node.text, quote=False)
    inner = "".join(to_html(child) for child in node.children)
    if node.tag == "#root":
        return inner
    attrs = "".join(
        ' %s="%s"' % (name, html.escape(value, quote=True)) for name, value in node.attrs.items()
    )
    if node.tag in VOID_TAGS:
        return "<%s%s>" % (node.tag, attrs)
    return "<%s%s>%s</%s>" % (node.tag, attrs, inner, node.tag)
