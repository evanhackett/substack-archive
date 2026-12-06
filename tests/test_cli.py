import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from substack_archive import cli
from substack_archive.net import HttpError

from . import fixtures as fx
from .test_archiver import LONG_BODY, FakeSubstack


class CommandLine(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name) / "out"
        paid = fx.post(2, "paid", "Paid", audience="only_paid", body_html=LONG_BODY, wordcount=200)
        self.site = FakeSubstack([fx.post(), paid])
        self.jars = []

        def fake_client(jar, delay):
            self.jars.append(jar)
            self.delay = delay
            return self.site

        patcher = mock.patch.object(cli, "Client", fake_client)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(cli.COOKIE_ENV, None)

    def run_cli(self, *argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = cli.main(list(argv))
            except SystemExit as exc:  # argparse exits for usage errors
                code = exc.code
        return code, stdout.getvalue(), stderr.getvalue()

    def test_archives_and_reports(self):
        code, out, err = self.run_cli("example.substack.com", "-o", str(self.out), "--delay", "0.25")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Done: 2 archived, 0 already up to date, 0 failed.", out)
        self.assertIn("1 paid post was saved as a preview only (supply a login cookie", out)
        self.assertIn(str(self.out / "index.html"), out)
        self.assertEqual(self.delay, 0.25)
        self.assertTrue((self.out / "posts/2024-03-05-hello-world.md").exists())

    def test_post_url_archives_just_that_post(self):
        code, out, _ = self.run_cli("https://example.substack.com/p/hello-world", "-o", str(self.out), "--format", "md")
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in (self.out / "posts").iterdir()), ["2024-03-05-hello-world.md"])

    def test_cookie_from_environment_counts_as_logged_in(self):
        os.environ[cli.COOKIE_ENV] = "substack.sid=abc"
        self.site.logged_in = True
        code, out, err = self.run_cli("example.substack.com", "-o", str(self.out))
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("preview only", out)
        self.assertEqual([(c.name, c.value, c.domain) for c in self.jars[0]], [("substack.sid", "abc", "example.substack.com")])

    def test_cookie_without_a_session_warns(self):
        code, _, err = self.run_cli("example.substack.com", "-o", str(self.out), "--cookie", "theme=dark", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("no unexpired substack.sid or connect.sid cookie", err)

    def test_usage_errors(self):
        for argv in (["ftp://nope"], ["example.substack.com", "--since", "yesterday"], ["example.substack.com", "--limit", "-1"]):
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("error", err)
        code, _, err = self.run_cli("example.substack.com", "--cookie", "novalue")
        self.assertEqual(code, 2)
        self.assertIn("NAME=VALUE", err)

    def test_failures_set_the_exit_status(self):
        self.site.broken.add("hello-world")
        code, out, err = self.run_cli("example.substack.com", "-o", str(self.out))
        self.assertEqual(code, 1)
        self.assertIn("1 failed", out)

    def test_listing_failure_is_explained(self):
        def refuse(url):
            raise HttpError(url, 403, "Forbidden")

        self.site.get_json = refuse
        code, _, err = self.run_cli("example.substack.com", "-o", str(self.out))
        self.assertEqual(code, 1)
        self.assertIn("HTTP 403", err)
        self.assertIn("check your login cookie", err)

    def test_old_python_is_refused_with_an_explanation(self):
        with mock.patch.object(cli.sys, "version_info", (3, 9, 6)):
            code, _, err = self.run_cli("example.substack.com", "-o", str(self.out))
        self.assertEqual(code, 2)
        self.assertIn("needs Python 3.10 or newer", err)
        self.assertFalse(self.out.exists())

    def test_default_output_directory_name(self):
        self.assertEqual(cli.default_output("example.substack.com").name, "example")
        self.assertEqual(cli.default_output("www.custom.example").name, "custom.example")
        self.assertEqual(cli.default_output("letters.custom.example").name, "letters.custom.example")


if __name__ == "__main__":
    unittest.main()
