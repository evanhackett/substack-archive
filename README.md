# substack-archive

Archive a Substack publication for offline reading: every post as a clean,
readable HTML page **and** a Markdown file, with images downloaded locally,
comment threads saved, and a browsable index.

- **No dependencies.** Pure Python standard library (3.10+). No browser, no Node.
- **Incremental.** Run it again and only new posts are fetched.
- **Paid posts** are archived in full when you supply your own login cookie.
- **Polite.** Requests are throttled and retried with backoff.

## Quick start

```bash
git clone <this repo> && cd substack-archive

# Archive a whole publication into ./example/
python3 -m substack_archive https://example.substack.com

# Custom domains work the same way
python3 -m substack_archive https://www.example.com -o ~/archives/example

# Just one post
python3 -m substack_archive https://example.substack.com/p/some-post
```

Then open `index.html` in the archive directory.

To install it as a command instead: `pipx install .` (or `pip install .`), then
run `substack-archive ...`.

## What you get

```
example/
  index.html                         browsable list of everything, with a filter box
  manifest.json                      what has been archived (drives incremental runs)
  posts/
    2024-03-05-some-post.html        the post, styled for reading, comments at the bottom
    2024-03-05-some-post.md          the post as Markdown with YAML front matter
    2024-03-05-some-post.comments.md the comment thread as a nested list
  images/
    2024-03-05-some-post/…           that post's images
```

The Markdown uses relative image paths, footnotes (`[^1]`) and `$$` math, so the
`posts/` folder can be dropped into Obsidian or rendered by Pandoc or GitHub.

## Paid posts

Without a login, Substack returns only the free preview of a paid post. Such
posts are still archived, but are labelled **Preview only** in the index and
`preview_only: true` in the Markdown front matter.

To archive them in full, give the tool the session cookie from a browser where
you are logged in and subscribed. The cookie is named `substack.sid` on
`*.substack.com` addresses and `connect.sid` on custom domains.

**Option 1: environment variable**

1. Open the publication in your browser, logged in.
2. Developer tools → Application (Chrome) or Storage (Firefox) → Cookies →
   copy the value of `substack.sid` (or `connect.sid`).
3. Run (use `connect.sid=` instead for a custom domain):

   ```bash
   read -rs SID        # paste the value and press Enter; nothing is shown
   export SUBSTACK_COOKIE="substack.sid=$SID"; unset SID
   python3 -m substack_archive https://example.substack.com
   ```

Reading the value with `read -s` keeps it out of your shell history and off
the screen. Typing `export SUBSTACK_COOKIE='substack.sid=...'` directly also
works, but that line, cookie included, is saved to your history file.

**Option 2: cookies.txt**

Export your cookies in Netscape format with a browser extension such as
"Get cookies.txt LOCALLY", then pass `--cookies path/to/cookies.txt`.

Posts that were saved as previews are upgraded automatically the first time you
run with a login. Cookies given this way are sent only to the publication's own
host, never to image servers.

Treat the cookie like a password: it grants access to your Substack account.
The included `.gitignore` excludes `cookies.txt` and `.env`.

## Options

| Option | Effect |
| --- | --- |
| `-o, --output DIR` | Archive directory (default: `./<publication name>`) |
| `--cookies FILE` | Netscape-format `cookies.txt` for paid posts |
| `--cookie NAME=VALUE` | A login cookie on the command line (prefer `SUBSTACK_COOKIE`) |
| `--format {both,html,md}` | What to write per post (default: `both`) |
| `--no-comments` | Skip comments |
| `--no-images` | Leave images pointing at Substack rather than downloading them |
| `--save-json` | Also keep the raw API response for each post |
| `--since YYYY-MM-DD` | Only posts published on or after this date |
| `--limit N` | Fetch at most N posts this run, newest first |
| `--force` | Re-download posts that are already archived (e.g. to refresh comments) |
| `--dry-run` | List what would be fetched, then stop |
| `--delay SECONDS` | Minimum pause between API requests (default: 1.0) |

A run can be interrupted at any time; progress is saved after every post, and
the same command picks up where it left off. Posts that failed are retried on
the next run. The exit status is non-zero if any post failed.

## What is and isn't preserved

- **Text, headings, lists, quotes, code, tables, footnotes**: preserved.
- **Images**: downloaded at the size Substack displays in a post (up to 1456px
  wide), not the original upload.
- **Tweets, image galleries, mentions, LaTeX**: rebuilt as static content from
  the data Substack embeds in the page.
- **YouTube and other iframes, embedded post cards**: replaced by a link.
- **Substack-hosted video and podcast audio**: not downloaded; the page links
  back to the original.
- **Comments**: saved as they were when the post was archived. Some
  publications show comments only to subscribers; without a login those come
  back empty.
- **Subscribe/share buttons and widgets**: removed.
- **Edits made to a post after it was archived**: not detected. Use `--force`
  to refresh.

## How it works

It uses the same JSON endpoints the Substack web app does. These are
undocumented and have changed before, so if Substack changes them again this
tool will need updating; `substack_archive/substack.py` documents exactly what
is relied on.

| Module | Role |
| --- | --- |
| `substack.py` | The Substack API: list posts, fetch a post, fetch comments, detect previews |
| `net.py` | HTTP client: cookies, throttling, retries |
| `dom.py` | A small HTML tree (the standard library has a tokenizer but no tree) |
| `cleanup.py` | Turns Substack's app-specific markup into plain HTML |
| `markdown.py` | HTML tree → Markdown |
| `render.py` | Page templates: post, comments, index |
| `store.py` | Manifest and atomic file writes |
| `archiver.py` | The run itself: what to fetch, fetching, writing, recording |
| `cli.py` | Command-line interface |

## Development

```bash
python3 -m unittest discover -s tests -t .
```

The tests use synthetic fixtures and a fake HTTP layer; they never touch the
network.

## A note on use

This is for keeping a personal copy of things you are entitled to read. The
content belongs to its authors: don't redistribute archives, and don't share
paid posts.
