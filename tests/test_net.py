import gzip
import http.client
import io
import os
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from email.message import Message

from substack_archive.net import Client, CookieError, HttpError, has_session, load_cookies


def headers(**values) -> Message:
    message = Message()
    for name, value in values.items():
        message[name.replace("_", "-")] = value
    return message


class FakeResponse(io.BytesIO):
    def __init__(self, body=b"{}", **header_values):
        super().__init__(body)
        self.headers = headers(**{"Content_Type": "application/json", **header_values})


def http_error(status, **header_values):
    return urllib.error.HTTPError("https://x.test/", status, "nope", headers(**header_values), io.BytesIO(b""))


class FakeOpener:
    """Replays a script of responses/exceptions and records what was asked for."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


def make_client(*script, **kwargs):
    sleeps = []
    opener = FakeOpener(*script)
    client = Client(opener=opener, sleep=sleeps.append, clock=lambda: 0.0, delay=0, **kwargs)
    return client, opener, sleeps


class Fetching(unittest.TestCase):
    def test_returns_body_and_content_type(self):
        client, opener, _ = make_client(FakeResponse(b'{"a": 1}', Content_Type="application/json; charset=utf-8"))
        response = client.get("https://x.test/api")
        self.assertEqual((response.json(), response.content_type), ({"a": 1}, "application/json"))
        self.assertIn("substack-archive", opener.requests[0].get_header("User-agent"))

    def test_gunzips_compressed_bodies(self):
        client, _, _ = make_client(FakeResponse(gzip.compress(b'{"a": 2}'), Content_Encoding="gzip"))
        self.assertEqual(client.get_json("https://x.test/api"), {"a": 2})

    def test_non_json_response_is_reported_as_an_http_error(self):
        client, _, _ = make_client(FakeResponse(b"<html>blocked</html>"))
        with self.assertRaisesRegex(HttpError, "not JSON"):
            client.get_json("https://x.test/api")


class Retrying(unittest.TestCase):
    def test_transient_failures_are_retried_with_backoff(self):
        client, opener, sleeps = make_client(
            http_error(503),
            urllib.error.URLError("connection reset"),
            http.client.IncompleteRead(b"par"),
            TimeoutError("timed out"),
            FakeResponse(b"ok"),
        )
        self.assertEqual(client.get("https://x.test/").body, b"ok")
        self.assertEqual(len(opener.requests), 5)
        self.assertEqual(sleeps, [1.0, 2.0, 4.0, 8.0])

    def test_retry_after_header_sets_the_wait_and_is_capped(self):
        client, _, sleeps = make_client(http_error(429, Retry_After="7"), http_error(429, Retry_After="9999"), FakeResponse())
        client.get("https://x.test/")
        self.assertEqual(sleeps, [7.0, 120.0])

    def test_gives_up_after_the_retry_budget(self):
        client, opener, sleeps = make_client(*[http_error(500)] * 3, retries=2)
        with self.assertRaises(HttpError) as caught:
            client.get("https://x.test/")
        self.assertEqual((caught.exception.status, len(opener.requests), len(sleeps)), (500, 3, 2))

    def test_client_errors_fail_immediately(self):
        client, opener, sleeps = make_client(http_error(404))
        with self.assertRaises(HttpError) as caught:
            client.get("https://x.test/missing")
        self.assertEqual((caught.exception.status, len(opener.requests), sleeps), (404, 1, []))
        self.assertIn("https://x.test/missing", str(caught.exception))


class Throttling(unittest.TestCase):
    def test_throttled_requests_are_spaced_and_unthrottled_ones_are_not(self):
        now = [100.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        opener = FakeOpener(*[FakeResponse() for _ in range(4)])
        client = Client(opener=opener, sleep=sleep, clock=lambda: now[0], delay=2.0)
        client.get("https://x.test/1")  # first request goes straight out
        client.get("https://x.test/2")  # must wait the full delay
        now[0] += 1.5
        client.get("https://x.test/3")  # 1.5s already passed; wait the rest
        client.get("https://cdn.test/img", throttle=False)
        self.assertEqual(sleeps, [2.0, 0.5])


NETSCAPE = """# Netscape HTTP Cookie File
.substack.com\tTRUE\t/\tTRUE\t%d\tsubstack.sid\tsecret-session
#HttpOnly_www.custom.example\tFALSE\t/\tTRUE\t%d\tconnect.sid\tcustom-session
.substack.com\tTRUE\t/\tTRUE\t%d\tab_test\t1
"""


class Cookies(unittest.TestCase):
    def cookies_file(self, expires):
        handle = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        handle.write(NETSCAPE % (expires, expires, expires))
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def cookie_header(self, jar, url):
        request = urllib.request.Request(url)
        jar.add_cookie_header(request)
        return request.get_header("Cookie")

    def test_cookies_file_logs_in_to_matching_hosts_only(self):
        jar = load_cookies(self.cookies_file(int(time.time()) + 3600), [], "pub.substack.com")
        self.assertTrue(has_session(jar, "pub.substack.com"))
        self.assertTrue(has_session(jar, "www.custom.example"))
        self.assertFalse(has_session(jar, "elsewhere.example"))
        self.assertIn("substack.sid=secret-session", self.cookie_header(jar, "https://pub.substack.com/api/v1/archive"))
        self.assertIsNone(self.cookie_header(jar, "https://substackcdn.com/image/fetch/x.png"))

    def test_expired_cookies_do_not_count_as_a_session(self):
        jar = load_cookies(self.cookies_file(int(time.time()) - 3600), [], "pub.substack.com")
        self.assertFalse(has_session(jar, "pub.substack.com"))

    def test_cookie_pair_is_scoped_to_the_publication_host(self):
        jar = load_cookies(None, ["connect.sid = abc=def "], "www.custom.example")
        self.assertTrue(has_session(jar, "www.custom.example"))
        self.assertEqual(self.cookie_header(jar, "https://www.custom.example/api/v1/posts/x"), "connect.sid=abc=def")
        self.assertIsNone(self.cookie_header(jar, "https://other.custom.example/"))
        self.assertIsNone(self.cookie_header(jar, "https://substackcdn.com/image.png"))
        self.assertIsNone(self.cookie_header(jar, "http://www.custom.example/insecure"))

    def test_unrelated_cookie_is_not_a_session(self):
        self.assertFalse(has_session(load_cookies(None, ["theme=dark"], "pub.substack.com"), "pub.substack.com"))

    def test_bad_inputs_raise_cookie_error(self):
        with self.assertRaisesRegex(CookieError, "NAME=VALUE"):
            load_cookies(None, ["just-a-value"], "pub.substack.com")
        with self.assertRaisesRegex(CookieError, "could not read"):
            load_cookies("/nonexistent/cookies.txt", [], "pub.substack.com")
        not_netscape = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        not_netscape.write('{"cookies": []}')
        not_netscape.close()
        self.addCleanup(os.unlink, not_netscape.name)
        with self.assertRaisesRegex(CookieError, "could not read"):
            load_cookies(not_netscape.name, [], "pub.substack.com")


if __name__ == "__main__":
    unittest.main()
