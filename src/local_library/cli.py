"""local-library: the offline library from the command line, for people and for coding agents (pi, Claude Code, ...).

local-library search "query" [--en "english terms"] [--sources library,zim,arxiv] [-k 8] [--scope folder,...]
local-library read <chunk id | file> [--page 1] [--pages 2]
local-library wiki "article" [--lang en|tr|de|...] [--section name] [--online]
local-library docs "pathlib.Path.glob" [--lib python] [--section name]
local-library list                       what is available offline
local-library index ...                  index the library now
local-library data ...                   download / update ZIM archives and arXiv data (online)
local-library web search "query" | web fetch URL [--find text]   search the web and read pages (online)
local-library skills install [--agent pi|claude] [--dir folder]   install the agent skills that use these commands

The same search and reading as the library MCP server (local-library-mcp), with the same LOCAL_LIBRARY_* settings.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import shutil
import sys
from pathlib import Path

SKILLS = Path(__file__).parent / "agent_skills"
SKILL_DIRS = {"pi": Path.home() / ".pi" / "agent" / "skills", "claude": Path.home() / ".claude" / "skills"}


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
    from local_library.servers.library.server import Library

    return _quiet(Library)


def cmd_search(a: argparse.Namespace) -> int:
    from local_library.servers.library.server import search_text

    print(_quiet(search_text, _library(), " ".join(a.query), a.en, a.sources, a.k, a.scope))
    return 0


def cmd_read(a: argparse.Namespace) -> int:
    from local_library.servers.library.server import read_text

    text = _quiet(read_text, _library(), a.source, a.page, a.pages)
    print(text)
    return 1 if text.startswith("Not found: ") else 0


def cmd_wiki(a: argparse.Namespace) -> int:
    from local_library.servers.library import zim

    print(_quiet(zim.wikipedia, " ".join(a.query), lang=a.lang, online=a.online, section=a.section))
    return 0


def cmd_docs(a: argparse.Namespace) -> int:
    from local_library.servers.library import zim

    print(_quiet(zim.docs, " ".join(a.query), library=a.lib, section=a.section))
    return 0


def _offline() -> tuple[Path, list[str], list[str], list[str]]:
    """The library folder, its subfolders, the offline Wikipedia archives and the offline docs."""
    from local_library.servers.common import library_dir
    from local_library.servers.library import zim

    root = library_dir()
    folders = (
        sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")) if root.is_dir() else []
    )
    wikis = [name for name, _, _ in _quiet(zim.archives) if name.startswith("wikipedia_")]
    docs = sorted({lib for lib, _ in zim.doc_archives()})
    return root, folders, wikis, docs


def cmd_list(a: argparse.Namespace) -> int:
    root, folders, wikis, docs = _offline()
    print(f"Library ({root}): {', '.join(folders) or 'empty'}")
    print(f"Offline Wikipedia: {', '.join(wikis) or 'none'}")
    print(f"Offline docs (for --lib): {', '.join(docs) or 'none'}")
    return 0


def local_library_command() -> str:
    """The local-library executable of this installation, with / so bash can run it as it is."""
    name = "local-library.exe" if os.name == "nt" else "local-library"
    exe = Path(sys.executable).parent / name
    found = str(exe) if exe.is_file() else shutil.which("local-library")
    if not found:
        raise SystemExit("local-library executable not found next to Python or on PATH: install the package first")
    return Path(found).resolve().as_posix()


def cmd_skills(a: argparse.Namespace) -> int:
    target = Path(a.dir).expanduser() if a.dir else SKILL_DIRS[a.agent]
    command = local_library_command()
    # The description tells the agent when to use a skill: name what this library holds. Install again after
    # adding folders or docs.
    _, folders, _, docs = _offline()
    fill = {
        "<local-library>": command,
        "<library-folders>": f"folders: {', '.join(folders)}" if folders else "its folders: see list",
        "<docs>": ", ".join(docs) if docs else "see list",
    }
    for skill in sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").is_file()):
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        for key, value in fill.items():
            text = text.replace(key, value)
        if " " in command:  # e.g. C:/Users/First Last/...: bash would split an unquoted $L at the space
            text = text.replace(f"L={command}\n", f'L="{command}"\n').replace("$L ", '"$L" ')
        dest = target / skill.name / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
        print(f"{skill.name}: {dest.as_posix()}")
    print(f"The skills run {command}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="local-library", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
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
    w.add_argument("--lang", default="en", help="Wikipedia language code: en (default), tr, de, fr, ...")
    w.add_argument("--section", default="", help="only this section of the article")
    w.add_argument("--online", action="store_true", help="skip the offline archive")
    w.set_defaults(fn=cmd_wiki)

    d = sub.add_parser("docs", help="offline programming documentation (DevDocs)")
    d.add_argument("query", nargs="+")
    d.add_argument("--lib", default="", help="python, numpy, pandas, ... (see: local-library list)")
    d.add_argument("--section", default="", help="only this section of the page")
    d.set_defaults(fn=cmd_docs)

    sub.add_parser("list", help="what is available offline").set_defaults(fn=cmd_list)
    sub.add_parser("index", help="index the library now (local-library index --help)", add_help=False)
    sub.add_parser("data", help="download / update ZIM and arXiv data (local-library data --help)", add_help=False)
    sub.add_parser("web", help="search the web and read pages (local-library web --help)", add_help=False)

    sk = sub.add_parser("skills", help="install the agent skills (local-library, web-search)")
    sk_sub = sk.add_subparsers(dest="action", required=True)
    i = sk_sub.add_parser("install", help="write the skills into an agent's skill folder (replaces older copies)")
    i.add_argument(
        "--agent",
        default="pi",
        choices=sorted(SKILL_DIRS),
        help="pi: ~/.pi/agent/skills (default), claude: ~/.claude/skills",
    )
    i.add_argument("--dir", default="", help="another skill folder")
    i.set_defaults(fn=cmd_skills)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            # "\n", not Windows' "\r\n": the output goes to an agent, where every "\r" is a wasted token
            stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    # index and data keep their own options: hand them the rest of the line
    if argv and argv[0] == "index":
        from local_library.servers.library.server import index_main

        index_main(argv[1:])
        return 0
    if argv and argv[0] == "data":
        from local_library.data import main as data_main

        return data_main(argv[1:])
    if argv and argv[0] == "web":
        from local_library.web import main as web_main

        return web_main(argv[1:])
    a = parser().parse_args(argv)
    return a.fn(a)


def cli() -> None:
    # Keyword search by default: an embedding model next to a large chat model costs VRAM and speed. A value set
    # by the user (in the environment) is kept.
    os.environ.setdefault("LOCAL_LIBRARY_EMBED_BACKEND", "none")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    cli()
