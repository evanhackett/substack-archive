"""Page templates: a post as HTML and as Markdown, comment threads, and the index."""

from __future__ import annotations

import datetime
import json
import re
from html import escape as h

from . import markdown
from .substack import PostInfo

STYLE = """
:root{color-scheme:light dark;--fg:#1c1c1c;--bg:#fff;--muted:#6b6b6b;--line:#e2e2e2;--soft:#f5f5f4;--accent:#b4490f}
@media (prefers-color-scheme:dark){:root{--fg:#e7e5e4;--bg:#161618;--muted:#a1a1a1;--line:#303034;--soft:#202024;--accent:#f0935a}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:18px/1.65 Georgia,"Iowan Old Style","Times New Roman",serif}
main{max-width:44rem;margin:0 auto;padding:1.5rem 1.25rem 5rem}
a{color:var(--accent)}
nav,.meta,.badge,.notice,.comments,.filter,.index time,.index .links{font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
nav{font-size:.85rem;margin-bottom:2rem}
nav a{text-decoration:none}
h1,h2,h3,h4{line-height:1.25;margin:2em 0 .6em}
header h1{font-size:2.1rem;margin:0 0 .4rem}
.subtitle{font-size:1.2rem;color:var(--muted);margin:0 0 .8rem}
.meta{font-size:.85rem;color:var(--muted);margin:0 0 2rem;padding-bottom:1rem;border-bottom:1px solid var(--line)}
.badge{font-size:.7rem;text-transform:uppercase;letter-spacing:.04em;border:1px solid var(--line);border-radius:3px;padding:0 .35em;color:var(--muted)}
.notice{font-size:.9rem;background:var(--soft);border-left:3px solid var(--accent);padding:.6rem .9rem;margin:0 0 2rem}
img{max-width:100%;height:auto}
figure{margin:1.8rem 0;text-align:center}
figcaption{font-size:.85rem;color:var(--muted);margin-top:.4rem}
figure.gallery img{margin:.2rem}
blockquote{margin:1.4rem 0;padding:0 0 0 1rem;border-left:3px solid var(--line);color:var(--muted)}
.pullquote{font-size:1.3rem;text-align:center;margin:2rem 1rem}
pre{background:var(--soft);padding:.9rem 1rem;overflow-x:auto;font-size:.82rem;line-height:1.5;border-radius:4px}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.88em}
hr{border:0;border-top:1px solid var(--line);margin:2.5rem 0}
table{border-collapse:collapse;margin:1.5rem 0;font-size:.9rem}
td,th{border:1px solid var(--line);padding:.35rem .6rem}
.embed{background:var(--soft);padding:.7rem 1rem;border-radius:4px;font-size:.92rem;overflow-wrap:anywhere}
blockquote.embed{border-left:3px solid var(--line);color:inherit}
.footnote{display:flex;gap:.6rem;font-size:.88rem;margin:.5rem 0}
.footnote-content p{margin:0 0 .5rem}
a.footnote-anchor{font-size:.75em;vertical-align:super;line-height:0;text-decoration:none;padding:0 .1em}
.comments{font-size:.9rem;line-height:1.5;margin-top:4rem;border-top:1px solid var(--line)}
.comment{margin:1.1rem 0}
.comment .comment{margin-left:.4rem;padding-left:1rem;border-left:2px solid var(--line)}
.comment .who{font-weight:600}
.comment .when{color:var(--muted);font-size:.8rem;margin-left:.4rem}
.comment p{margin:.25rem 0 .5rem;overflow-wrap:anywhere}
.filter{width:100%;font-size:1rem;padding:.5rem .7rem;margin:0 0 1rem;border:1px solid var(--line);border-radius:4px;background:var(--bg);color:var(--fg)}
.index ul{list-style:none;padding:0;margin:0}
.index li{display:flex;gap:.8rem;align-items:baseline;padding:.3rem 0;border-bottom:1px solid var(--line)}
.index time{flex:0 0 3.6rem;font-size:.8rem;color:var(--muted)}
.index .title{flex:1}
.index .title small{display:block;color:var(--muted);font-size:.85rem}
.index .links{font-size:.75rem;white-space:nowrap}
""".strip()

FILTER_SCRIPT = """
const q=document.getElementById('q');
q.addEventListener('input',()=>{
  const t=q.value.toLowerCase();
  document.querySelectorAll('.index li').forEach(li=>{li.hidden=!li.textContent.toLowerCase().includes(t)});
  document.querySelectorAll('.index section').forEach(s=>{s.hidden=!s.querySelector('li:not([hidden])')});
});
""".strip()

_URL = re.compile(r"https?://[^\s<>\"]+")
PREVIEW_NOTICE = "Only the free preview of this paid post was archived."


def _page(title: str, body: str) -> str:
    return (
        '<!doctype html>\n<html>\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>%s</title>\n<style>\n%s\n</style>\n</head>\n<body>\n<main>\n%s\n</main>\n</body>\n</html>\n"
        % (h(title), STYLE, body)
    )


def long_date(date: str) -> str:
    try:
        d = datetime.date.fromisoformat(date)
    except ValueError:
        return date
    return "%s %d, %d" % (d.strftime("%B"), d.day, d.year)


def count_comments(comments: list[dict]) -> int:
    return sum(1 + count_comments(c.get("children") or []) for c in comments)


def _comment_author(comment: dict) -> str:
    return comment.get("name") or "Anonymous"


def _comment_text(comment: dict) -> str:
    return "" if comment.get("deleted") else (comment.get("body") or "")


# -- HTML -------------------------------------------------------------------


def post_html(info: PostInfo, publication: str, body_html: str, comments: list[dict] | None, preview: bool) -> str:
    meta = []
    if info.authors:
        meta.append(h(", ".join(info.authors)))
    meta.append('<time datetime="%s">%s</time>' % (h(info.date), h(long_date(info.date))))
    if info.paid:
        meta.append('<span class="badge">Paid</span>')
    if info.podcast_url:
        meta.append('<a href="%s">Audio</a>' % h(info.podcast_url))
    meta.append('<a href="%s">Original</a>' % h(info.url))

    parts = [
        '<nav><a href="../index.html">&larr; %s</a></nav>' % h(publication),
        "<header>",
        "<h1>%s</h1>" % h(info.title),
    ]
    if info.subtitle:
        parts.append('<p class="subtitle">%s</p>' % h(info.subtitle))
    parts += ['<p class="meta">%s</p>' % " · ".join(meta), "</header>"]
    if preview:
        parts.append('<p class="notice">%s</p>' % h(PREVIEW_NOTICE))
    parts.append("<article>\n%s\n</article>" % body_html)
    if comments:
        parts.append(
            '<section class="comments">\n<h2>Comments (%d)</h2>\n%s\n</section>'
            % (count_comments(comments), "\n".join(_comment_html(c) for c in comments))
        )
    return _page("%s — %s" % (info.title, publication), "\n".join(parts))


def _linkify(text: str) -> str:
    out, position = [], 0
    for match in _URL.finditer(text):
        url = match.group(0).rstrip(".,;:!?)'")
        out.append(h(text[position : match.start()]))
        out.append('<a href="%s">%s</a>' % (h(url), h(url)))
        position = match.start() + len(url)
    out.append(h(text[position:]))
    return "".join(out)


def _comment_html(comment: dict) -> str:
    text = _comment_text(comment)
    if text:
        paragraphs = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
        body = "".join("<p>%s</p>" % _linkify(p.strip()).replace("\n", "<br>") for p in paragraphs)
    else:
        body = "<p><em>[deleted]</em></p>"
    replies = "".join(_comment_html(c) for c in comment.get("children") or [])
    return '<div class="comment"><span class="who">%s</span><span class="when">%s</span>%s%s</div>' % (
        h(_comment_author(comment)),
        h((comment.get("date") or "")[:10]),
        body,
        replies,
    )


# -- Markdown ---------------------------------------------------------------


def _yaml(value) -> str:
    """A YAML flow scalar or sequence. JSON strings are valid double-quoted YAML."""
    return json.dumps(value, ensure_ascii=False)


def post_markdown(
    info: PostInfo, publication: str, body_md: str, preview: bool, comments_file: str | None
) -> str:
    front = [
        "---",
        "title: %s" % _yaml(info.title),
    ]
    if info.subtitle:
        front.append("subtitle: %s" % _yaml(info.subtitle))
    front += [
        "date: %s" % info.date,
        "authors: %s" % _yaml(info.authors),
        "publication: %s" % _yaml(publication),
        "url: %s" % _yaml(info.url),
        "type: %s" % info.type,
        "audience: %s" % info.audience,
    ]
    if preview:
        front.append("preview_only: true")
    front.append("---")

    parts = ["\n".join(front), "# %s" % markdown.escape(info.title)]
    if info.subtitle:
        parts.append("*%s*" % markdown.escape(info.subtitle))
    if preview:
        parts.append("> %s" % PREVIEW_NOTICE)
    if info.podcast_url:
        parts.append("[Audio](%s)" % info.podcast_url)
    if body_md.strip():
        parts.append(body_md.strip())
    if comments_file:
        parts.append("---\n\n[Comments](%s)" % comments_file)
    return "\n\n".join(parts) + "\n"


def comments_markdown(info: PostInfo, post_file: str, comments: list[dict]) -> str:
    title = "# Comments on [%s](%s)" % (markdown.escape(info.title), post_file)
    return "\n\n".join([title] + [_comment_markdown(c) for c in comments]) + "\n"


def _comment_markdown(comment: dict) -> str:
    head = "**%s**" % markdown.escape(_comment_author(comment))
    if comment.get("date"):
        head += " · %s" % comment["date"][:10]
    text = _comment_text(comment)
    blocks = [head, markdown.plain_text(text) if text else "*[deleted]*"]
    blocks += [_comment_markdown(c) for c in comment.get("children") or []]
    return "- " + markdown.indent("\n\n".join(blocks), 2)[2:]


# -- index ------------------------------------------------------------------


def index_html(publication: str, publication_url: str, entries: list[dict]) -> str:
    """The archive's front page. ``entries`` are manifest records for archived posts."""
    entries = sorted(entries, key=lambda e: (e["date"], e["id"]), reverse=True)
    parts = [
        "<header>",
        "<h1>%s</h1>" % h(publication),
        '<p class="meta">%d archived posts · <a href="%s">%s</a></p>'
        % (len(entries), h(publication_url), h(publication_url)),
        "</header>",
        '<input class="filter" id="q" type="search" placeholder="Filter posts…" autocomplete="off">',
        '<div class="index">',
    ]
    year = None
    for entry in entries:
        if entry["date"][:4] != year:
            if year is not None:
                parts.append("</ul>\n</section>")
            year = entry["date"][:4]
            parts.append("<section>\n<h2>%s</h2>\n<ul>" % h(year))
        parts.append(_index_row(entry))
    if year is not None:
        parts.append("</ul>\n</section>")
    parts += ["</div>", "<script>\n%s\n</script>" % FILTER_SCRIPT]
    return _page(publication, "\n".join(parts))


def _index_row(entry: dict) -> str:
    files = entry.get("files") or {}
    target = files.get("html") or files.get("md") or entry["url"]
    try:
        day = datetime.date.fromisoformat(entry["date"]).strftime("%b %d")
    except ValueError:
        day = entry["date"]
    badges = ""
    if entry.get("status") == "preview":
        badges += ' <span class="badge">Preview only</span>'
    elif entry.get("audience") not in (None, "everyone"):
        badges += ' <span class="badge">Paid</span>'
    if entry.get("type") not in (None, "newsletter"):
        badges += ' <span class="badge">%s</span>' % h(entry["type"])
    subtitle = "<small>%s</small>" % h(entry["subtitle"]) if entry.get("subtitle") else ""
    links = []
    if files.get("html") and files.get("md"):
        links.append('<a href="%s">md</a>' % h(files["md"]))
    links.append('<a href="%s">original</a>' % h(entry["url"]))
    return '<li><time datetime="%s">%s</time><span class="title"><a href="%s">%s</a>%s%s</span><span class="links">%s</span></li>' % (
        h(entry["date"]),
        h(day),
        h(target),
        h(entry["title"]),
        badges,
        subtitle,
        " · ".join(links),
    )
