import unittest
from urllib.parse import parse_qs, urlparse

from substack_archive.net import HttpError
from substack_archive.substack import PostInfo, Substack, is_preview, parse_target, publication_name

from . import fixtures as fx


class FakeClient:
    """Serves ``get_json`` from a function of the URL and records every URL."""

    def __init__(self, handler):
        self.handler = handler
        self.urls = []

    def get_json(self, url):
        self.urls.append(url)
        return self.handler(urlparse(url).path, {k: v[0] for k, v in parse_qs(urlparse(url).query).items()})


def items(*ids):
    return [{"id": i, "slug": "post-%d" % i} for i in ids]


class Listing(unittest.TestCase):
    def test_follows_cursors_until_there_is_none(self):
        pages = {None: (items(1, 2), "c1"), "c1": (items(3, 4), "c2"), "c2": (items(5), None)}

        def handler(path, query):
            self.assertEqual((path, query["sort"], query["limit"]), ("/api/v1/archive", "new", "25"))
            self.assertNotIn("offset", query)  # rejected by the live API
            posts, cursor = pages[query.get("cursor")]
            return {"posts": posts, "nextCursor": cursor}

        client = FakeClient(handler)
        api = Substack(client, "https://example.substack.com/")
        self.assertEqual([p["id"] for p in api.iter_posts()], [1, 2, 3, 4, 5])
        self.assertEqual(len(client.urls), 3)
        self.assertTrue(client.urls[0].startswith("https://example.substack.com/api/v1/archive?"))

    def test_stops_if_a_cursor_only_repeats_known_posts(self):
        client = FakeClient(lambda path, query: {"posts": items(1, 2), "nextCursor": "same"})
        self.assertEqual([p["id"] for p in Substack(client, "https://x.test").iter_posts()], [1, 2])
        self.assertEqual(len(client.urls), 2)

    def test_empty_publication(self):
        client = FakeClient(lambda path, query: {"posts": [], "nextCursor": None})
        self.assertEqual(list(Substack(client, "https://x.test").iter_posts()), [])

    def test_legacy_list_responses_page_by_offset(self):
        everything = items(*range(1, 31))

        def handler(path, query):
            offset = int(query.get("offset", 0))
            return everything[offset : offset + 25]

        client = FakeClient(handler)
        self.assertEqual(len(list(Substack(client, "https://x.test").iter_posts())), 30)
        self.assertIn("offset=25", client.urls[1])


class SinglePostAndComments(unittest.TestCase):
    def test_get_post_quotes_the_slug_and_validates_the_reply(self):
        client = FakeClient(lambda path, query: fx.post() if path.endswith("/hello%20world") else {"error": "x"})
        api = Substack(client, "https://x.test")
        self.assertEqual(api.get_post("hello world")["id"], 1)
        with self.assertRaisesRegex(HttpError, "does not look like a post"):
            api.get_post("missing")

    def test_get_comments_asks_for_the_whole_tree(self):
        client = FakeClient(lambda path, query: {"comments": fx.COMMENTS})
        self.assertEqual(Substack(client, "https://x.test").get_comments(42), fx.COMMENTS)
        self.assertIn("/api/v1/post/42/comments?", client.urls[0])
        self.assertIn("all_comments=true", client.urls[0])

    def test_get_comments_tolerates_missing_list(self):
        self.assertEqual(Substack(FakeClient(lambda p, q: {}), "https://x.test").get_comments(1), [])


class Helpers(unittest.TestCase):
    def test_parse_target(self):
        self.assertEqual(parse_target("example.substack.com"), ("https://example.substack.com", None))
        self.assertEqual(parse_target("https://www.custom.example/archive?sort=new"), ("https://www.custom.example", None))
        self.assertEqual(parse_target("https://example.substack.com/p/my-post?utm=1"), ("https://example.substack.com", "my-post"))
        self.assertEqual(parse_target("https://example.substack.com/p/my-post/comments"), ("https://example.substack.com", "my-post"))
        for bad in ("ftp://example.com", "https://"):
            with self.assertRaises(ValueError):
                parse_target(bad)

    def test_is_preview(self):
        words = " ".join(["word"] * 100)
        full = "<p>%s</p>" % words
        self.assertFalse(is_preview(fx.post(audience="everyone", body_html="<p>short</p>", wordcount=1000)))
        self.assertFalse(is_preview(fx.post(audience="only_paid", body_html=full, wordcount=110)))
        self.assertTrue(is_preview(fx.post(audience="only_paid", body_html=full, wordcount=400)))
        self.assertTrue(is_preview(fx.post(audience="founding", body_html="", wordcount=20)))
        self.assertTrue(is_preview(fx.post(audience="only_paid", body_html=None, wordcount=20)))
        # Nothing to be missing: a paid post with no text at all (e.g. a discussion thread).
        self.assertFalse(is_preview(fx.post(audience="only_paid", body_html="", wordcount=0)))

    def test_publication_name_matches_on_publication_id(self):
        self.assertEqual(publication_name(fx.post()), "The Example Letter")
        self.assertIsNone(publication_name(fx.post(publishedBylines=[])))
        self.assertIsNone(publication_name(fx.post(publication_id=999)))

    def test_post_info_from_listing_item(self):
        info = PostInfo.from_api(fx.listing(fx.post(slug="a/b c", comment_count=None, audience="only_paid")), "https://example.substack.com")
        self.assertEqual((info.date, info.name, info.authors, info.comment_count, info.paid), ("2024-03-05", "2024-03-05-a-b-c", ["Ada Author"], 0, True))

    def test_post_info_fills_gaps(self):
        info = PostInfo.from_api({"id": 3, "slug": "bare"}, "https://example.substack.com/")
        self.assertEqual((info.title, info.url, info.audience, info.date), ("bare", "https://example.substack.com/p/bare", "everyone", "0000-00-00"))


if __name__ == "__main__":
    unittest.main()
