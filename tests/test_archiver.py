"""End-to-end runs against a fake Substack, writing a real archive to a temp directory."""

import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from substack_archive.archiver import Archiver, Options
from substack_archive.net import HttpError, Response
from substack_archive.store import Manifest, ManifestError
from substack_archive.substack import Substack

from . import fixtures as fx

BASE = "https://example.substack.com"
PNG = b"\x89PNG\r\n\x1a\n fake image bytes"
LONG_BODY = "<p>%s</p>" % " ".join(["word"] * 200)


class FakeSubstack:
    """An in-memory publication speaking the same HTTP surface the archiver uses."""

    def __init__(self, posts, comments=None, logged_in=False):
        self.posts = {p["slug"]: p for p in posts}
        self.comments = comments or {}
        self.logged_in = logged_in
        self.broken: set[str] = set()  # slugs or image URLs that fail
        self.requests: list[str] = []

    # -- the Client interface -------------------------------------------------

    def get_json(self, url):
        self.requests.append(url)
        parsed = urlparse(url)
        path = parsed.path
        if path == "/api/v1/archive":
            newest_first = sorted(self.posts.values(), key=lambda p: p["post_date"], reverse=True)
            start = int(parse_qs(parsed.query).get("cursor", ["0"])[0])
            page = newest_first[start : start + 2]  # tiny pages to exercise paging
            more = start + 2 < len(newest_first)
            return {"posts": [fx.listing(p) for p in page], "nextCursor": str(start + 2) if more else None}
        if path.startswith("/api/v1/posts/"):
            slug = path.rsplit("/", 1)[1]
            if slug in self.broken or slug not in self.posts:
                raise HttpError(url, 500 if slug in self.broken else 404, "nope")
            post = dict(self.posts[slug])
            if post["audience"] != "everyone" and not self.logged_in:
                post["body_html"] = "<p>Just the teaser.</p>"
            return post
        if path.startswith("/api/v1/post/") and path.endswith("/comments"):
            post_id = int(path.split("/")[4])
            if post_id in self.broken:
                raise HttpError(url, 500, "nope")
            return {"comments": self.comments.get(post_id, [])}
        raise AssertionError("unexpected request: %s" % url)

    def get(self, url, *, throttle=True):
        self.requests.append(url)
        assert not throttle, "images must not be throttled like API calls"
        if url in self.broken:
            raise HttpError(url, 404, "gone")
        if "not-an-image" in url:
            return Response(b"<html>", "text/html")
        return Response(PNG, "image/png")

    def count(self, fragment):
        return sum(fragment in url for url in self.requests)


def default_posts():
    return [
        fx.post(1, "first-post", "First Post", "2023-12-30T10:00:00.000Z",
                body_html="<p>Opening.%s</p>%s%s%s" % (fx.FOOTNOTE_ANCHOR, fx.captioned_image(), fx.SUBSCRIBE_WIDGET, fx.FOOTNOTE),
                comment_count=4),  # fmt: skip
        fx.post(2, "second-post", "Second <Post> & More", "2024-01-15T10:00:00.000Z"),
        fx.post(3, "paid-post", "Paid Post", "2024-02-01T10:00:00.000Z", audience="only_paid", body_html=LONG_BODY, wordcount=200),
    ]


class ArchiverTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name) / "archive"
        self.site = FakeSubstack(default_posts(), comments={1: fx.COMMENTS})
        self.logs: list[str] = []
        self.warnings: list[str] = []

    def run_archiver(self, slug=None, authenticated=False, **options):
        archiver = Archiver(
            Substack(self.site, BASE), self.out, Options(**options),
            authenticated=authenticated, log=self.logs.append, warn=self.warnings.append,
        )  # fmt: skip
        return archiver.run(slug)

    def read(self, relative):
        return (self.out / relative).read_text(encoding="utf-8")

    def manifest(self):
        return json.loads(self.read("manifest.json"))


class FullRun(ArchiverTestCase):
    def test_writes_html_markdown_images_comments_index_and_manifest(self):
        summary = self.run_archiver()
        self.assertEqual((summary.listed, summary.archived, summary.previews, summary.failed), (3, 3, 1, []))

        html = self.read("posts/2023-12-30-first-post.html")
        self.assertIn("<title>First Post — The Example Letter</title>", html)
        self.assertIn("<h1>First Post</h1>", html)
        self.assertIn("Ada Author", html)
        self.assertIn('<time datetime="2023-12-30">December 30, 2023</time>', html)
        self.assertIn('<a href="https://example.substack.com/p/first-post">Original</a>', html)
        self.assertNotIn("subscription-widget", html)
        self.assertIn("<h2>Comments (4)</h2>", html)
        self.assertIn('<a href="https://example.org/page">https://example.org/page</a>.', html)
        self.assertIn("A reply &lt;b&gt;", html)
        self.assertIn("<em>[deleted]</em>", html)

        images = list((self.out / "images/2023-12-30-first-post").iterdir())
        self.assertEqual([p.suffix for p in images], [".png"])
        self.assertEqual(images[0].read_bytes(), PNG)
        local = "../images/2023-12-30-first-post/%s" % images[0].name
        self.assertIn('<img src="%s"' % local, html)

        md = self.read("posts/2023-12-30-first-post.md")
        self.assertTrue(md.startswith('---\ntitle: "First Post"\nsubtitle: "A subtitle"\ndate: 2023-12-30\nauthors: ["Ada Author"]\n'))
        self.assertIn("\n# First Post\n\n*A subtitle*\n\nOpening.[^1]\n\n![Chart](%s)\n" % local, md)
        self.assertIn("\n[^1]: The note", md)
        self.assertTrue(md.endswith("---\n\n[Comments](2023-12-30-first-post.comments.md)\n"))

        comments = self.read("posts/2023-12-30-first-post.comments.md")
        self.assertTrue(comments.startswith("# Comments on [First Post](2023-12-30-first-post.md)\n\n- **Reader One** · 2024-03-05\n\n  First line\\\n  second line\n"))
        self.assertIn("\n  - **Ada Author** · 2024-03-05\n\n    A reply \\<b>\n", comments)
        self.assertIn("\n  - **Anonymous** · 2024-03-06\n\n    *[deleted]*\n", comments)
        self.assertIn("\n- **Reader Two** · 2024-03-07\n\n  1\\. looks like a list\n", comments)

        entry = self.manifest()["posts"]["1"]
        self.assertEqual((entry["status"], entry["images"], entry["image_errors"], entry["comments"]), ("ok", 1, 0, 4))
        self.assertEqual(entry["files"], {
            "html": "posts/2023-12-30-first-post.html",
            "md": "posts/2023-12-30-first-post.md",
            "comments_md": "posts/2023-12-30-first-post.comments.md",
        })  # fmt: skip
        self.assertEqual(self.manifest()["publication"], {"name": "The Example Letter", "url": BASE})
        self.assertEqual(self.warnings, [])

    def test_index_lists_posts_newest_first_grouped_by_year(self):
        self.run_archiver()
        index = self.read("index.html")
        self.assertIn("<h1>The Example Letter</h1>", index)
        self.assertIn("3 archived posts", index)
        positions = [index.index(marker) for marker in ("<h2>2024</h2>", "Paid Post", "Second &lt;Post&gt; &amp; More", "<h2>2023</h2>", "First Post")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('<a href="posts/2024-01-15-second-post.html">', index)
        self.assertIn('<a href="posts/2024-01-15-second-post.md">md</a>', index)
        self.assertIn("Preview only", index)

    def test_paid_post_without_login_is_marked_as_preview(self):
        self.run_archiver()
        self.assertEqual(self.manifest()["posts"]["3"]["status"], "preview")
        self.assertIn("Only the free preview of this paid post was archived.", self.read("posts/2024-02-01-paid-post.html"))
        md = self.read("posts/2024-02-01-paid-post.md")
        self.assertIn("\naudience: only_paid\npreview_only: true\n---\n", md)
        self.assertIn("Just the teaser.", md)

    def test_post_without_comments_makes_no_comment_request_or_file(self):
        self.run_archiver()
        self.assertEqual(self.site.count("/comments"), 1)  # only post 1 reports any
        self.assertFalse((self.out / "posts/2024-01-15-second-post.comments.md").exists())
        self.assertNotIn("Comments", self.read("posts/2024-01-15-second-post.md"))


class Incremental(ArchiverTestCase):
    def test_second_run_fetches_nothing_and_new_posts_are_picked_up(self):
        self.run_archiver()
        self.site.requests.clear()
        summary = self.run_archiver()
        self.assertEqual((summary.up_to_date, summary.archived), (3, 0))
        self.assertEqual(self.site.count("/api/v1/posts/"), 0)

        new = fx.post(4, "new-post", "New Post", "2024-03-01T10:00:00.000Z")
        self.site.posts["new-post"] = new
        summary = self.run_archiver()
        self.assertEqual((summary.up_to_date, summary.archived), (3, 1))
        self.assertIn("New Post", self.read("index.html"))

    def test_logging_in_later_upgrades_previews_once(self):
        self.run_archiver()
        self.site.logged_in = True
        summary = self.run_archiver(authenticated=True)
        self.assertEqual((summary.archived, summary.previews), (1, 0))
        self.assertEqual(self.manifest()["posts"]["3"]["status"], "ok")
        self.assertNotIn("free preview", self.read("posts/2024-02-01-paid-post.html"))

    def test_preview_that_stays_a_preview_when_logged_in_is_not_refetched_forever(self):
        self.run_archiver(authenticated=True)  # logged in, but not subscribed: still a preview
        self.assertEqual(self.manifest()["posts"]["3"]["status"], "preview")
        self.assertEqual(self.run_archiver(authenticated=True).archived, 0)

    def test_failed_post_is_reported_recorded_and_retried(self):
        self.site.broken.add("second-post")
        summary = self.run_archiver()
        self.assertEqual((summary.archived, summary.failed), (2, ["second-post"]))
        self.assertEqual(self.manifest()["posts"]["2"]["status"], "failed")
        self.assertIn("FAILED", self.warnings[0])
        self.assertNotIn("Second", self.read("index.html"))

        self.site.broken.clear()
        summary = self.run_archiver()
        self.assertEqual((summary.archived, summary.up_to_date, summary.failed), (1, 2, []))
        self.assertEqual(self.manifest()["posts"]["2"]["status"], "ok")

    def test_failed_refresh_keeps_the_good_copy_on_record(self):
        self.run_archiver()
        self.site.broken.add("second-post")
        summary = self.run_archiver(force=True)
        self.assertEqual(summary.failed, ["second-post"])
        self.assertEqual(self.manifest()["posts"]["2"]["status"], "ok")

    def test_deleted_output_file_is_restored(self):
        self.run_archiver()
        (self.out / "posts/2024-01-15-second-post.md").unlink()
        self.assertEqual(self.run_archiver().archived, 1)
        self.assertTrue((self.out / "posts/2024-01-15-second-post.md").exists())

    def test_force_refetches_posts_but_reuses_nothing_stale(self):
        self.run_archiver()
        self.site.requests.clear()
        self.assertEqual(self.run_archiver(force=True).archived, 3)
        self.assertEqual(self.site.count("substackcdn.com"), 1)  # image downloaded again

    def test_images_already_on_disk_are_not_downloaded_again(self):
        self.run_archiver()
        (self.out / "posts/2023-12-30-first-post.html").unlink()
        self.site.requests.clear()
        self.run_archiver()
        self.assertEqual(self.site.count("substackcdn.com"), 0)
        self.assertIn("../images/2023-12-30-first-post/", self.read("posts/2023-12-30-first-post.html"))


class OptionsAndEdges(ArchiverTestCase):
    def test_since_and_limit_take_the_newest(self):
        summary = self.run_archiver(since="2024-01-01", limit=1)
        self.assertEqual((summary.listed, summary.archived), (2, 1))
        self.assertEqual(list(self.manifest()["posts"]), ["3"])

    def test_dry_run_writes_nothing(self):
        summary = self.run_archiver(dry_run=True)
        self.assertEqual(summary.archived, 0)
        self.assertFalse(self.out.exists())
        self.assertTrue(any("Paid Post  [paid]" in line for line in self.logs))

    def test_single_format_and_no_images_no_comments(self):
        self.run_archiver(formats=("md",), images=False, comments=False)
        self.assertFalse((self.out / "posts/2023-12-30-first-post.html").exists())
        self.assertFalse((self.out / "images").exists())
        self.assertEqual(self.site.count("/comments"), 0)
        self.assertIn("![Chart](%s)" % fx.IMAGE_SRC, self.read("posts/2023-12-30-first-post.md"))
        self.assertIn('<a href="posts/2023-12-30-first-post.md">First Post</a>', self.read("index.html"))
        # Asking for HTML later fills it in.
        self.assertEqual(self.run_archiver(formats=("html", "md")).archived, 3)
        self.assertTrue((self.out / "posts/2023-12-30-first-post.html").exists())

    def test_save_json_keeps_the_raw_post_and_comments(self):
        self.run_archiver(save_json=True)
        raw = json.loads(self.read("posts/2023-12-30-first-post.json"))
        self.assertEqual((raw["post"]["id"], len(raw["comments"])), (1, 2))

    def test_single_post_is_always_fetched(self):
        self.run_archiver("second-post")
        self.assertEqual(list(self.manifest()["posts"]), ["2"])
        self.site.requests.clear()
        self.assertEqual(self.run_archiver("second-post").archived, 1)
        self.assertEqual(self.site.count("/api/v1/archive"), 0)

    def test_image_failures_keep_the_remote_url(self):
        bad = fx.IMAGE_SRC.replace("aaaa", "not-an-image")
        gone = fx.IMAGE_SRC.replace("aaaa", "gone")
        self.site.broken.add(gone)
        self.site.posts["second-post"]["body_html"] = fx.captioned_image() + fx.captioned_image(src=bad) + fx.captioned_image(src=gone)
        self.run_archiver("second-post")
        entry = self.manifest()["posts"]["2"]
        self.assertEqual((entry["status"], entry["images"], entry["image_errors"]), ("ok", 1, 2))
        html = self.read("posts/2024-01-15-second-post.html")
        self.assertIn(bad.replace("&", "&amp;"), html)
        self.assertEqual(len(self.warnings), 2)

    def test_comment_failure_does_not_fail_the_post(self):
        self.site.broken.add(1)
        summary = self.run_archiver("first-post")
        self.assertEqual((summary.archived, summary.failed), (1, []))
        self.assertIsNone(self.manifest()["posts"]["1"]["comments"])
        self.assertIn("comments for first-post could not be fetched", self.warnings[0])

    def test_post_with_empty_body_still_archives(self):
        self.site.posts["second-post"]["body_html"] = None
        self.run_archiver("second-post")
        self.assertIn("# Second \\<Post> & More\n", self.read("posts/2024-01-15-second-post.md"))

    def test_publication_name_falls_back_to_the_host(self):
        self.site.posts["second-post"]["publishedBylines"] = []
        self.run_archiver("second-post")
        self.assertEqual(self.manifest()["publication"]["name"], "example.substack.com")

    def test_corrupt_manifest_is_refused_not_overwritten(self):
        self.out.mkdir(parents=True)
        (self.out / "manifest.json").write_text("{ not json")
        with self.assertRaisesRegex(ManifestError, "not a valid manifest"):
            self.run_archiver()
        self.assertEqual((self.out / "manifest.json").read_text(), "{ not json")

    def test_manifest_round_trip(self):
        manifest = Manifest.load(self.out / "manifest.json")
        manifest.put(7, {"status": "ok"})
        manifest.save()
        self.assertEqual(Manifest.load(self.out / "manifest.json").get("7"), {"status": "ok"})
        self.assertEqual([p.name for p in self.out.iterdir()], ["manifest.json"])  # no .part left behind


if __name__ == "__main__":
    unittest.main()
