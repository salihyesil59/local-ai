"""local-library web: search the web and read web pages, with the Python standard library only (no API key).

local-library web search "query" [-n 8]
local-library web fetch URL [--find TEXT] [--max-chars 12000] [--offset 0]

search: DuckDuckGo's HTML results, one block per result: title, URL, snippet.
fetch:  the page as plain text (scripts, styles and navigation dropped), cut to --max-chars;
        --offset continues a long page where the last call stopped; --find keeps only the lines around
        each line that contains TEXT (and lists the page's headings when none does).

This is the only part of local-library that needs the internet (besides `wiki --online` and `local-library data`).
"""

from __future__ import annotations

import argparse
import gzip
import html
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
TIMEOUT = 20


class WebError(Exception):
    """A failure to show as one line: no results, a refused search, an HTTP error."""


def http_get(url: str, data: bytes | None = None) -> tuple[str, str, str]:
    """The decoded body, its content type and the final URL after redirects."""
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.8,tr;q=0.6",
            "Accept-Encoding": "gzip",
        },
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read(8 * 1024 * 1024)
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        charset = r.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace"), r.headers.get_content_type(), r.geturl()


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def real_url(href: str) -> str:
    """DuckDuckGo wraps result links as //duckduckgo.com/l/?uddg=<url>."""
    if href.startswith("//"):
        href = "https:" + href
    q = urllib.parse.urlparse(href)
    if "duckduckgo.com" in q.netloc and q.path.startswith("/l/"):
        target = urllib.parse.parse_qs(q.query).get("uddg")
        if target:
            return target[0]
    return href


def search(query: str, n: int = 8) -> str:
    body = urllib.parse.urlencode({"q": query, "kl": "wt-wt"}).encode()
    page, _, _ = http_get("https://html.duckduckgo.com/html/", data=body)
    return format_results(page, n)


def format_results(page: str, n: int) -> str:
    """DuckDuckGo's HTML result page as numbered blocks of title, URL and snippet; ads are left out."""
    links = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S)
    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|td|div)>', page, re.S)
    if not links:
        if "anomaly" in page.lower() or "captcha" in page.lower():
            raise WebError(
                "search refused by DuckDuckGo (rate limit). Wait a minute and try again, or fetch a known URL instead."
            )
        raise WebError("no results")
    out = []
    for i, (href, title) in enumerate(links[:n]):
        url = real_url(html.unescape(href))
        if "duckduckgo.com/y.js" in url:  # ads
            continue
        snippet = clean(snippets[i]) if i < len(snippets) else ""
        out.append(f"{len(out) + 1}. {clean(title)}\n   {url}\n   {snippet}")
    return "\n\n".join(out)


class TextOnly(HTMLParser):
    SKIP = {
        "script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe", "template", "aside", "button",
    }  # fmt: skip
    BLOCK = {
        "p", "div", "br", "li", "tr", "section", "article", "pre", "blockquote",
        "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "dd", "dt",
    }  # fmt: skip

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self.in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag in self.BLOCK:
            self.parts.append("\n")
            if tag in ("h1", "h2", "h3"):
                self.parts.append("## ")
            elif tag == "li":
                self.parts.append("- ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag == "title":
            self.in_title = False
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)

    def text(self) -> str:
        t = "".join(self.parts)
        t = re.sub(r"[ \t\r\f\v]+", " ", t)
        t = re.sub(r" *\n *", "\n", t)
        # Drop lines with no letters or digits: empty list items and headings left by menus and icons.
        t = "\n".join(line for line in t.split("\n") if not line or re.search(r"\w", line))
        return re.sub(r"\n{3,}", "\n\n", t).strip()


def page_text(body: str, ctype: str) -> tuple[str, str]:
    """The title and plain text of a page; a page that is not HTML is returned as it is."""
    if "html" not in ctype and not body.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        return "", body
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    title = clean(m.group(1)) if m else ""
    # Start at the main content when the page marks it, so menus above it are left out.
    start = re.search(r'<main\b|<article\b|role="main"', body, re.I)
    if start:
        body = body[body.rfind("<", 0, start.start() + 1) :]
    p = TextOnly()
    p.feed(body)
    return title, p.text()


def fetch(url: str, max_chars: int = 12000, offset: int = 0, find: str = "") -> str:
    if not re.match(r"^https?://", url):
        url = "https://" + url
    body, ctype, final = http_get(url)
    title, text = page_text(body, ctype)
    return format_page(final, title, text, max_chars, offset, find)


def format_page(url: str, title: str, text: str, max_chars: int, offset: int, find: str) -> str:
    if find:
        found = find_parts(text, find)
        if not found:
            headings = [line[3:] for line in text.split("\n") if line.startswith("## ")]
            out = f"URL: {url}\n'{find}' is not on this page ({len(text)} characters)."
            if headings:
                out += "\nHeadings: " + "; ".join(headings[:60])
            return out
        text = found
    part = text[offset : offset + max_chars]
    what = f"lines around '{find}'" if find else "page text"
    lines = [f"URL: {url}"]
    if title:
        lines.append(f"Title: {title}")
    lines += [f"Characters {offset}-{offset + len(part)} of {len(text)} ({what})", "", part]
    if offset + max_chars < len(text):
        again = f' --find "{find}"' if find else ""
        lines += ["", f"[cut: continue with{again} --offset {offset + max_chars}]"]
    return "\n".join(lines)


def find_parts(text: str, term: str, before: int = 2, after: int = 15) -> str:
    """Only the lines around each line that contains term (case ignored), with '...' between the parts."""
    lines = text.split("\n")
    needle = term.casefold()
    spans: list[list[int]] = []
    for i, line in enumerate(lines):
        if needle in line.casefold():
            lo, hi = max(0, i - before), min(len(lines), i + after + 1)
            if spans and lo <= spans[-1][1]:
                spans[-1][1] = hi
            else:
                spans.append([lo, hi])
    return "\n...\n".join("\n".join(lines[lo:hi]).strip("\n") for lo, hi in spans)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="local-library web", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search", help="search the web (DuckDuckGo)")
    s.add_argument("query", nargs="+")
    s.add_argument("-n", type=int, default=8, help="number of results (default: 8)")
    f = sub.add_parser("fetch", help="read a web page as plain text")
    f.add_argument("url")
    f.add_argument("--max-chars", type=int, default=12000)
    f.add_argument("--offset", type=int, default=0)
    f.add_argument("--find", default="", help="show only the lines around this text")
    a = p.parse_args(argv)
    try:
        if a.cmd == "search":
            print(search(" ".join(a.query), a.n))
        else:
            print(fetch(a.url, a.max_chars, a.offset, a.find))
    except WebError as e:
        print(e)
        return 1
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} for {getattr(e, 'url', '')}")
        return 1
    except urllib.error.URLError as e:
        print(f"could not connect: {e.reason}")
        return 1
    except TimeoutError:
        print("timed out")
        return 1
    return 0
