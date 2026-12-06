"""Substack's (undocumented) publication API.

Verified against live publications in December 2026:

* ``GET /api/v1/archive?sort=new&limit=25[&cursor=...]`` lists posts, newest
  first, as ``{"posts": [...], "nextCursor": "..."}``. ``limit`` above 25 and
  the old ``offset`` parameter are rejected with HTTP 400. List items carry
  metadata but no body.
* ``GET /api/v1/posts/<slug>`` returns one post including ``body_html``. For
  a paid post the body is silently cut down to the free preview (or empty)
  unless the request carries a subscriber's session cookie.
* ``GET /api/v1/post/<id>/comments?all_comments=true`` returns the whole
  comment tree, or an empty list where comments are subscriber-only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator
from urllib.parse import quote, urlencode, urlparse

from .net import HttpError

PAGE_SIZE = 25
# A full body has roughly as many words as the API's ``wordcount`` (0.9-1.3x
# in practice); previews measured 0.01-0.5x.
PREVIEW_RATIO = 0.8
_TAG = re.compile(r"<[^>]+>")


def parse_target(url: str) -> tuple[str, str | None]:
    """Split a user-supplied URL into ``(publication base URL, post slug or None)``."""
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("not a web address: %r" % url)
    match = re.match(r"^/p/([^/]+)", parsed.path)
    return "%s://%s" % (parsed.scheme, parsed.netloc), match.group(1) if match else None


def is_preview(post: dict) -> bool:
    """True if a paid post's body is only the free preview (or missing entirely)."""
    if post.get("audience") in (None, "everyone"):
        return False
    expected = post.get("wordcount") or 0
    words = len(_TAG.sub(" ", post.get("body_html") or "").split())
    return expected > 0 and words < PREVIEW_RATIO * expected


def publication_name(post: dict) -> str | None:
    """The name of the publication a post belongs to, if the post JSON carries it."""
    for byline in post.get("publishedBylines") or []:
        for membership in byline.get("publicationUsers") or []:
            publication = membership.get("publication") or {}
            if publication.get("id") == post.get("publication_id") and publication.get("name"):
                return publication["name"]
    return None


@dataclass
class PostInfo:
    """The handful of post fields the archive uses, from either a list item or a full post."""

    id: int
    slug: str
    title: str
    subtitle: str
    date: str  # YYYY-MM-DD (UTC)
    type: str
    audience: str
    url: str
    authors: list[str]
    comment_count: int
    podcast_url: str | None

    @classmethod
    def from_api(cls, post: dict, base_url: str) -> "PostInfo":
        slug = post["slug"]
        return cls(
            id=post["id"],
            slug=slug,
            title=post.get("title") or slug,
            subtitle=post.get("subtitle") or "",
            date=(post.get("post_date") or "")[:10] or "0000-00-00",
            type=post.get("type") or "newsletter",
            audience=post.get("audience") or "everyone",
            url=post.get("canonical_url") or "%s/p/%s" % (base_url.rstrip("/"), slug),
            authors=[b["name"] for b in post.get("publishedBylines") or [] if b.get("name")],
            comment_count=post.get("comment_count") or 0,
            podcast_url=post.get("podcast_url") or None,
        )

    @property
    def name(self) -> str:
        """File name stem for this post: date first so a directory listing sorts by time."""
        return "%s-%s" % (self.date, re.sub(r"[^A-Za-z0-9._-]+", "-", self.slug)[:100].strip("-."))

    @property
    def paid(self) -> bool:
        return self.audience != "everyone"


class Substack:
    def __init__(self, client, base_url: str):
        self.client = client
        self.base_url = base_url.rstrip("/")

    def iter_posts(self) -> Iterator[dict]:
        """Every post's list metadata, newest first."""
        seen: set = set()
        cursor, offset = None, 0
        while True:
            params = {"sort": "new", "limit": PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor
            elif offset:
                params["offset"] = offset
            data = self.client.get_json("%s/api/v1/archive?%s" % (self.base_url, urlencode(params)))
            if isinstance(data, dict):
                posts, cursor = data.get("posts") or [], data.get("nextCursor")
                more = bool(cursor)
            else:  # the older API shape: a bare list, paged by offset
                posts, cursor = data or [], None
                offset += len(posts)
                more = len(posts) >= PAGE_SIZE
            fresh = [p for p in posts if p.get("id") not in seen]
            seen.update(p.get("id") for p in fresh)
            yield from fresh
            if not more or not fresh:  # "not fresh" also guards against a cursor that loops
                return

    def get_post(self, slug: str) -> dict:
        url = "%s/api/v1/posts/%s" % (self.base_url, quote(slug, safe=""))
        post = self.client.get_json(url)
        if not (isinstance(post, dict) and "id" in post and "slug" in post):
            raise HttpError(url, None, "response does not look like a post")
        return post

    def get_comments(self, post_id) -> list[dict]:
        query = urlencode({"token": "", "all_comments": "true", "sort": "best_first"})
        data = self.client.get_json("%s/api/v1/post/%s/comments?%s" % (self.base_url, post_id, query))
        return (data.get("comments") if isinstance(data, dict) else None) or []
