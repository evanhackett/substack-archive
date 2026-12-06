"""The archiving run: decide what to fetch, fetch it, write files, record it."""

from __future__ import annotations

import datetime
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from . import cleanup, dom, markdown, render
from .net import HttpError
from .store import MANIFEST_NAME, Manifest, write_bytes, write_text
from .substack import PostInfo, Substack, is_preview, publication_name

IMAGE_WORKERS = 4
IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "image/svg+xml": ".svg",
}


@dataclass
class Options:
    formats: tuple[str, ...] = ("html", "md")
    comments: bool = True
    images: bool = True
    save_json: bool = False
    force: bool = False
    limit: int | None = None
    since: str | None = None  # YYYY-MM-DD
    dry_run: bool = False


@dataclass
class Summary:
    listed: int = 0
    up_to_date: int = 0
    archived: int = 0
    previews: int = 0
    failed: list[str] = field(default_factory=list)


def _stderr(message: str) -> None:
    print(message, file=sys.stderr)


class Archiver:
    """Archives one publication into ``out_dir``.

    Layout::

        out_dir/index.html            browsable list of everything archived
        out_dir/manifest.json         state for incremental runs
        out_dir/posts/<date>-<slug>.html|.md|.comments.md|.json
        out_dir/images/<date>-<slug>/<hash>.<ext>
    """

    def __init__(
        self,
        api: Substack,
        out_dir: Path,
        options: Options,
        *,
        authenticated: bool = False,
        log=print,
        warn=_stderr,
    ):
        self.api = api
        self.out = Path(out_dir)
        self.options = options
        self.authenticated = authenticated
        self.log = log
        self.warn = warn
        self.manifest = Manifest.load(self.out / MANIFEST_NAME)

    # -- the run ------------------------------------------------------------

    def run(self, slug: str | None = None) -> Summary:
        """Archive the whole publication, or just the post with ``slug``."""
        options = self.options
        summary = Summary()
        fetched: dict[str, dict] = {}
        if slug:
            post = self.api.get_post(slug)
            fetched[post["slug"]] = post
            listed = [post]
        else:
            self.log("Listing posts at %s ..." % self.api.base_url)
            listed = list(self.api.iter_posts())
        infos = [PostInfo.from_api(post, self.api.base_url) for post in listed]
        if options.since:
            infos = [i for i in infos if i.date >= options.since]
        summary.listed = len(infos)

        # A post named explicitly is always (re)fetched.
        todo = [i for i in infos if slug or self._needs_fetch(i)]
        summary.up_to_date = len(infos) - len(todo)
        if options.limit is not None:
            todo = todo[: options.limit]
        self.log("%d posts listed, %d already archived, %d to fetch." % (len(infos), summary.up_to_date, len(todo)))

        if options.dry_run:
            for info in todo:
                self.log("  %s  %s%s" % (info.date, info.title, "  [paid]" if info.paid else ""))
            return summary

        try:
            for number, info in enumerate(todo, 1):
                prefix = "[%d/%d] %s  %s" % (number, len(todo), info.date, info.title)
                try:
                    post = fetched.get(info.slug) or self.api.get_post(info.slug)
                    entry = self._archive_post(post)
                except HttpError as exc:
                    self.warn("%s — FAILED: %s" % (prefix, exc))
                    summary.failed.append(info.slug)
                    self._record_failure(info, str(exc))
                    continue
                self.manifest.put(info.id, entry)
                self.manifest.save()
                summary.archived += 1
                summary.previews += entry["status"] == "preview"
                self.log("%s — %s" % (prefix, _describe(entry)))
        finally:
            # Also on Ctrl-C or a crash: leave an index that matches what is on disk.
            if self.manifest.posts:
                self._write_index()
        return summary

    def _needs_fetch(self, info: PostInfo) -> bool:
        entry = self.manifest.get(info.id)
        if entry is None or self.options.force or entry.get("status") == "failed":
            return True
        if entry.get("status") == "preview" and self.authenticated and not entry.get("authenticated"):
            return True  # archived without a login before; now there is one
        files = entry.get("files") or {}
        return any(
            fmt not in files or not (self.out / files[fmt]).exists() for fmt in self.options.formats
        )

    def _record_failure(self, info: PostInfo, error: str) -> None:
        previous = self.manifest.get(info.id)
        if previous and previous.get("status") != "failed":
            return  # keep the record of the good copy already on disk
        entry = _base_entry(info)
        entry.update(status="failed", error=error)
        self.manifest.put(info.id, entry)
        self.manifest.save()

    # -- one post -----------------------------------------------------------

    def _archive_post(self, post: dict) -> dict:
        options = self.options
        info = PostInfo.from_api(post, self.api.base_url)
        preview = is_preview(post)
        publication = self._publication(post)

        body = cleanup.clean(dom.parse(post.get("body_html") or ""), info.url)
        image_count = image_errors = 0
        if options.images:
            urls = cleanup.image_urls(body)
            local = self._download_images(urls, info.name)
            cleanup.rewrite_images(body, local)
            image_count, image_errors = len(local), len(urls) - len(local)

        comments = None
        if options.comments and info.comment_count:
            try:
                comments = self.api.get_comments(info.id)
            except HttpError as exc:
                self.warn("  comments for %s could not be fetched: %s" % (info.slug, exc))

        posts_dir = self.out / "posts"
        files: dict[str, str] = {}
        if "html" in options.formats:
            files["html"] = "posts/%s.html" % info.name
            write_text(
                self.out / files["html"],
                render.post_html(info, publication, dom.to_html(body), comments, preview),
            )
        if "md" in options.formats:
            files["md"] = "posts/%s.md" % info.name
            comments_name = "%s.comments.md" % info.name if comments else None
            write_text(
                self.out / files["md"],
                render.post_markdown(info, publication, markdown.to_markdown(body), preview, comments_name),
            )
            if comments:
                files["comments_md"] = "posts/%s" % comments_name
                write_text(posts_dir / comments_name, render.comments_markdown(info, "%s.md" % info.name, comments))
        if options.save_json:
            files["json"] = "posts/%s.json" % info.name
            raw = {"post": post, "comments": comments}
            write_text(self.out / files["json"], json.dumps(raw, indent=1, ensure_ascii=False) + "\n")

        entry = _base_entry(info)
        entry.update(
            status="preview" if preview else "ok",
            authenticated=self.authenticated,
            archived_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            files=files,
            images=image_count,
            image_errors=image_errors,
            comments=render.count_comments(comments) if comments is not None else None,
        )
        return entry

    def _publication(self, post: dict) -> str:
        name = self.manifest.publication.get("name") or publication_name(post)
        if not name:
            name = urlparse(self.api.base_url).netloc
        self.manifest.publication = {"name": name, "url": self.api.base_url}
        return name

    def _download_images(self, urls: list[str], post_name: str) -> dict[str, str]:
        """Download images concurrently; return ``{remote url: path relative to posts/}``.

        Files are named by a hash of their URL, so re-archiving a post reuses
        what is already on disk. Images that fail keep their remote URL.
        """
        folder = self.out / "images" / post_name
        client = self.api.client

        def fetch(url: str) -> str | None:
            stem = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
            existing = sorted(p for p in folder.glob(stem + ".*") if p.suffix != ".part")
            if existing and not self.options.force:
                return existing[0].name
            try:
                response = client.get(url, throttle=False)
            except HttpError as exc:
                self.warn("  image failed: %s" % exc)
                return None
            extension = IMAGE_TYPES.get(response.content_type)
            if extension is None:
                self.warn("  image skipped (%s is not an image type): %s" % (response.content_type, url))
                return None
            write_bytes(folder / (stem + extension), response.body)
            return stem + extension

        if not urls:
            return {}
        with ThreadPoolExecutor(max_workers=IMAGE_WORKERS) as pool:
            names = list(pool.map(fetch, urls))
        return {url: "../images/%s/%s" % (post_name, name) for url, name in zip(urls, names) if name}

    def _write_index(self) -> None:
        entries = [e for e in self.manifest.posts.values() if e.get("status") in ("ok", "preview")]
        name = self.manifest.publication.get("name") or urlparse(self.api.base_url).netloc
        write_text(self.out / "index.html", render.index_html(name, self.api.base_url, entries))


def _base_entry(info: PostInfo) -> dict:
    return {
        "id": info.id,
        "slug": info.slug,
        "title": info.title,
        "subtitle": info.subtitle,
        "date": info.date,
        "type": info.type,
        "audience": info.audience,
        "url": info.url,
    }


def _describe(entry: dict) -> str:
    notes = ["preview only" if entry["status"] == "preview" else "ok"]
    if entry["images"]:
        notes.append("%d images" % entry["images"])
    if entry["image_errors"]:
        notes.append("%d images failed" % entry["image_errors"])
    if entry["comments"]:
        notes.append("%d comments" % entry["comments"])
    return ", ".join(notes)
