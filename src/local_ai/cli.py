"""local-ai: the offline library from the command line, for people and for coding agents (pi, Claude Code, ...).

local-ai search "query" [--en "english terms"] [--sources library,zim,arxiv] [-k 8] [--scope folder,...]
local-ai read <chunk id | file> [--page 1] [--pages 2]
local-ai wiki "article" [--lang en|tr] [--section name] [--online]
local-ai docs "pathlib.Path.glob" [--lib python] [--section name]
local-ai list                       what is available offline
local-ai index ...                  index the library now (same as local-ai-index)
local-ai data ...                   download / update ZIM archives and arXiv data (online)

The same search and reading as the library MCP server (local-ai-library), with the same LOCAL_AI_* settings.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys


def _quiet(fn, *args, **kwargs):
    """Run fn with the library's progress messages kept off the output; they are shown when fn fails."""
    noise = io.StringIO()
    try:
        with contextlib.redirect_stderr(noise):
            return fn(*args, **kwargs)
    except BaseException:
        sys.stderr.write(noise.getvalue())
        raise


def _library():
    from local_ai.servers.library.server import Library

    return _quiet(Library)


def cmd_search(a: argparse.Namespace) -> int:
    from local_ai.servers.library.server import search_text

    print(_quiet(search_text, _library(), " ".join(a.query), a.en, a.sources, a.k, a.scope))
    return 0


def cmd_read(a: argparse.Namespace) -> int:
    from local_ai.servers.library.server import read_text

    text = _quiet(read_text, _library(), a.source, a.page, a.pages)
    print(text)
    return 1 if text.startswith("Not found: ") else 0


def cmd_wiki(a: argparse.Namespace) -> int:
    from local_ai.servers.library import zim

    print(_quiet(zim.wikipedia, " ".join(a.query), lang=a.lang, online=a.online, section=a.section))
    return 0


def cmd_docs(a: argparse.Namespace) -> int:
    from local_ai.servers.library import zim

    print(_quiet(zim.docs, " ".join(a.query), library=a.lib, section=a.section))
    return 0


def cmd_list(a: argparse.Namespace) -> int:
    from local_ai.servers.common import library_dir
    from local_ai.servers.library import zim

    root = library_dir()
    folders = sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    print(f"Library ({root}): {', '.join(folders) or 'empty'}")
    names = [name for name, _, _ in _quiet(zim.archives)]
    print(f"Offline Wikipedia: {', '.join(n for n in names if n.startswith('wikipedia_')) or 'none'}")
    print(f"Offline docs (for --lib): {', '.join(sorted({lib for lib, _ in zim.doc_archives()})) or 'none'}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="local-ai", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("search", help="find passages in the library (and optionally Wikipedia, docs, arXiv)")
    s.add_argument("query", nargs="+")
    s.add_argument("--en", default="", help="English key terms; recommended when the query is not English")
    s.add_argument("--sources", default="library", help="comma list of library, zim, arxiv (default: library)")
    s.add_argument("-k", type=int, default=8, help="number of hits, at most 20 (default: 8)")
    s.add_argument(
        "--scope", default="", help="search only these folders of the library, e.g. quantum-mechanics,cosmology"
    )
    s.set_defaults(fn=cmd_search)

    r = sub.add_parser("read", help="read more of a search hit: a chunk id, or a file as search shows it")
    r.add_argument("source")
    r.add_argument("--page", type=int, default=1)
    r.add_argument("--pages", type=int, default=2)
    r.set_defaults(fn=cmd_read)

    w = sub.add_parser("wiki", help="a Wikipedia article: the offline archive first, online when it has none")
    w.add_argument("query", nargs="+")
    w.add_argument("--lang", default="en", choices=["en", "tr"])
    w.add_argument("--section", default="", help="only this section of the article")
    w.add_argument("--online", action="store_true", help="skip the offline archive")
    w.set_defaults(fn=cmd_wiki)

    d = sub.add_parser("docs", help="offline programming documentation (DevDocs)")
    d.add_argument("query", nargs="+")
    d.add_argument("--lib", default="", help="python, numpy, pandas, ... (see: local-ai list)")
    d.add_argument("--section", default="", help="only this section of the page")
    d.set_defaults(fn=cmd_docs)

    sub.add_parser("list", help="what is available offline").set_defaults(fn=cmd_list)
    sub.add_parser("index", help="index the library now (local-ai index --help)", add_help=False)
    sub.add_parser("data", help="download / update ZIM and arXiv data (local-ai data --help)", add_help=False)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            # "\n", not Windows' "\r\n": the output goes to an agent, where every "\r" is a wasted token
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    # index and data keep their own options: hand them the rest of the line
    if argv and argv[0] == "index":
        from local_ai.servers.library.server import index_main

        index_main(argv[1:])
        return 0
    if argv and argv[0] == "data":
        from local_ai.data import main as data_main

        return data_main(argv[1:])
    a = parser().parse_args(argv)
    return a.fn(a)


def cli() -> None:
    # Keyword search by default: an embedding model next to a large chat model costs VRAM and speed. A value set
    # by the user (in the environment) is kept.
    os.environ.setdefault("LOCAL_AI_EMBED_BACKEND", "none")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    cli()
