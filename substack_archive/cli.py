"""Command-line interface."""

from __future__ import annotations

import argparse
import datetime
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from . import __version__
from .archiver import Archiver, Options
from .net import Client, CookieError, HttpError, has_session, load_cookies
from .store import ManifestError
from .substack import Substack, parse_target

COOKIE_ENV = "SUBSTACK_COOKIE"
FORMATS = {"both": ("html", "md"), "html": ("html",), "md": ("md",)}


def _date(value: str) -> str:
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError("expected a date like 2024-01-31, got %r" % value) from None


def _non_negative(kind):
    def convert(value: str):
        number = kind(value)
        if number < 0:
            raise argparse.ArgumentTypeError("must not be negative")
        return number

    return convert


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="substack-archive",
        description="Archive a Substack publication (or a single post) as offline HTML and Markdown.",
        epilog=(
            "Runs are incremental: posts already in the archive are skipped. "
            "For paid posts, pass your browser's login cookie with --cookies or the %s "
            "environment variable (see the README)." % COOKIE_ENV
        ),
    )
    parser.add_argument("url", help="publication URL (https://example.substack.com) or a single post URL (.../p/slug)")
    parser.add_argument("-o", "--output", metavar="DIR", help="archive directory (default: ./<publication name>)")
    parser.add_argument("--cookies", metavar="FILE", help="Netscape-format cookies.txt exported from your browser")
    parser.add_argument(
        "--cookie",
        metavar="NAME=VALUE",
        action="append",
        default=[],
        help="a login cookie, e.g. substack.sid=... (repeatable; prefer the %s environment variable, "
        "which keeps the value off the command line)" % COOKIE_ENV,
    )
    parser.add_argument("--format", choices=sorted(FORMATS), default="both", help="what to write per post (default: both)")
    parser.add_argument("--no-comments", action="store_true", help="do not fetch comments")
    parser.add_argument("--no-images", action="store_true", help="leave images pointing at Substack instead of downloading them")
    parser.add_argument("--save-json", action="store_true", help="also keep the raw API response for each post")
    parser.add_argument("--since", metavar="YYYY-MM-DD", type=_date, help="only posts published on or after this date")
    parser.add_argument("--limit", metavar="N", type=_non_negative(int), help="fetch at most N posts this run (newest first)")
    parser.add_argument("--force", action="store_true", help="re-download posts that are already archived")
    parser.add_argument("--dry-run", action="store_true", help="list what would be fetched and stop")
    parser.add_argument(
        "--delay", metavar="SECONDS", type=_non_negative(float), default=1.0,
        help="minimum pause between API requests (default: 1.0)",
    )  # fmt: skip
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return parser


def default_output(host: str) -> Path:
    name = host
    if name.endswith(".substack.com"):
        name = name[: -len(".substack.com")]
    elif name.startswith("www."):
        name = name[len("www.") :]
    return Path.cwd() / name


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < (3, 10):
        # Not just a preference: before 3.10 the standard cookie loader silently drops the
        # "#HttpOnly_" lines that browsers export session cookies as, so logins would not work.
        print("error: substack-archive needs Python 3.10 or newer (this is %s)." % sys.version.split()[0], file=sys.stderr)
        return 2
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        base_url, slug = parse_target(args.url)
    except ValueError as exc:
        parser.error(str(exc))
    host = urlparse(base_url).hostname

    pairs = list(args.cookie)
    if os.environ.get(COOKIE_ENV):
        pairs.append(os.environ[COOKIE_ENV])
    try:
        jar = load_cookies(args.cookies, pairs, host)
    except CookieError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    authenticated = has_session(jar, host)
    if (args.cookies or pairs) and not authenticated:
        print(
            "warning: no unexpired substack.sid or connect.sid cookie for %s was supplied; "
            "paid posts will be previews." % host,
            file=sys.stderr,
        )

    out_dir = Path(args.output).expanduser() if args.output else default_output(host)
    options = Options(
        formats=FORMATS[args.format],
        comments=not args.no_comments,
        images=not args.no_images,
        save_json=args.save_json,
        force=args.force,
        limit=args.limit,
        since=args.since,
        dry_run=args.dry_run,
    )
    api = Substack(Client(jar, delay=args.delay), base_url)

    try:
        archiver = Archiver(api, out_dir, options, authenticated=authenticated)
        summary = archiver.run(slug)
    except ManifestError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except HttpError as exc:
        print("error: %s" % exc, file=sys.stderr)
        if exc.status in (401, 403):
            print("The publication refused the request; if it is private, check your login cookie.", file=sys.stderr)
        elif exc.status == 404:
            print("Nothing found there; check that the address is a Substack publication or post.", file=sys.stderr)
        return 1
    except OSError as exc:
        print("error: could not write the archive: %s" % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted. Progress is saved; run the same command again to continue.", file=sys.stderr)
        return 130

    if args.dry_run:
        return 0
    print("Done: %d archived, %d already up to date, %d failed." % (summary.archived, summary.up_to_date, len(summary.failed)))
    if summary.previews:
        if authenticated:
            hint = "your cookie may have expired, or your subscription does not cover them"
        else:
            hint = "supply a login cookie to archive them in full"
        if summary.previews == 1:
            print("1 paid post was saved as a preview only (%s)." % hint.replace("them", "it"))
        else:
            print("%d paid posts were saved as previews only (%s)." % (summary.previews, hint))
    if summary.archived or summary.up_to_date:
        print("Open %s" % (out_dir / "index.html"))
    return 1 if summary.failed else 0
