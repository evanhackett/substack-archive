"""On-disk state: atomic file writes and the archive manifest."""

from __future__ import annotations

import json
import os
from pathlib import Path

MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1


def write_bytes(path: Path, data: bytes) -> None:
    """Write via a temporary file so an interrupted run never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def write_text(path: Path, text: str) -> None:
    write_bytes(path, text.encode("utf-8"))


class ManifestError(Exception):
    pass


class Manifest:
    """What has been archived so far, keyed by Substack post id.

    This is what makes runs incremental: a post recorded here as complete is
    not fetched again.
    """

    def __init__(self, path: Path):
        self.path = path
        self.publication: dict = {}
        self.posts: dict[str, dict] = {}

    @classmethod
    def load(cls, path: Path) -> "Manifest":
        manifest = cls(path)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                manifest.publication = dict(data.get("publication") or {})
                manifest.posts = dict(data["posts"])
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ManifestError(
                    "%s is not a valid manifest (%s). Move it aside to start the archive afresh." % (path, exc)
                ) from None
        return manifest

    def save(self) -> None:
        data = {"version": MANIFEST_VERSION, "publication": self.publication, "posts": self.posts}
        write_text(self.path, json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n")

    def get(self, post_id) -> dict | None:
        return self.posts.get(str(post_id))

    def put(self, post_id, entry: dict) -> None:
        self.posts[str(post_id)] = entry
