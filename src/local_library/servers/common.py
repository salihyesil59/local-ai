"""Shared helpers for the MCP servers and the command line: settings from LOCAL_LIBRARY_* environment variables,
FastMCP import compatibility, embeddings and small text utilities."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

from local_library import load_numpy

if TYPE_CHECKING:
    import numpy as np

# Embeddings: Unsloth Studio's usual port; LOCAL_LIBRARY_BASE_URL for others.
DEFAULT_BASE_URL = "http://localhost:8888/v1"


def __getattr__(name: str):
    """FastMCP is imported on first use: the mcp package takes ~0.7 s to load, which the command line never needs."""
    if name != "FastMCP":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:  # mcp >= 2 renamed FastMCP to MCPServer
        from mcp.server.mcpserver import MCPServer as FastMCP
    globals()["FastMCP"] = FastMCP
    return FastMCP


def library_dir() -> Path:
    """LOCAL_LIBRARY_DIR (default ~/local-library): the user's own PDF / .md / .txt files, in folders of their
    choosing. Its folder notebooks/ holds one folder per notebook."""
    return Path(os.environ.get("LOCAL_LIBRARY_DIR") or "~/local-library").expanduser()


DATA_FOLDER = ".local-library"  # hidden folder of the library: the search index and caches; never indexed itself


def data_dir() -> Path:
    """<library>/.local-library: the search index (library.sqlite), downloaded arXiv PDFs and metadata. It lives
    with the library, so the library folder can be moved or copied as one, and deleting it only costs a re-index."""
    root = library_dir().resolve() / DATA_FOLDER
    root.mkdir(parents=True, exist_ok=True)
    return root


def cache_dir(name: str) -> Path:
    path = data_dir() / "cache" / name
    path.mkdir(parents=True, exist_ok=True)
    return path


NOTEBOOKS = "notebooks"  # the folder of the library that holds the notebooks, one folder each


def zim_paths() -> list[Path]:
    """LOCAL_LIBRARY_ZIM_DIR (default ~/wiki-zim): folders and/or .zim files, separated by os.pathsep."""
    value = os.environ.get("LOCAL_LIBRARY_ZIM_DIR")
    if value is None:
        value = str(Path("~/wiki-zim"))
    return [Path(p).expanduser() for p in value.split(os.pathsep) if p.strip()]


def zim_files() -> list[Path]:
    """All .zim files found in zim_paths() (folders searched recursively), sorted by name."""
    files = set()
    for path in zim_paths():
        if path.is_dir():
            files.update(path.rglob("*.zim"))
        elif path.suffix == ".zim" and path.is_file():
            files.add(path)
    return sorted(files, key=lambda p: p.name)


def slugify(text: str, max_len: int = 60) -> str:
    """Turn arbitrary (also Turkish) text into a safe file/directory name."""
    text = text.replace("ı", "i").replace("İ", "I")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:max_len].strip("-") or "untitled"


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"\w+", text or "", flags=re.UNICODE)]


# Words that carry no topic; they split the word pairs of fts_phrases and are left out of fts_all.
STOP_WORDS = set(
    "a an the of in on at to for from by with and or is are was be as it its this that these those how what why "
    "when which who do does into than then there their about over under between".split()
)


def fts_query(*texts: str) -> str:
    """Build a safe SQLite FTS5 OR-query from free text (any language)."""
    words = []
    for text in texts:
        for w in _words(text):
            if len(w) > 1 and w not in words:
                words.append(w)
    return " OR ".join(f'"{w}"' for w in words[:64])


def fts_phrases(*texts: str) -> str:
    """An FTS5 query for the adjacent word pairs of each text ("harmonic oscillator"), so passages that use the
    terms together rank above passages that only mention each word somewhere. Empty for single words."""
    pairs: list[str] = []
    for text in texts:
        words = _words(text)
        for a, b in zip(words, words[1:], strict=False):
            pair = f'"{a} {b}"'
            if len(a) > 1 and len(b) > 1 and a not in STOP_WORDS and b not in STOP_WORDS and pair not in pairs:
                pairs.append(pair)
    return " OR ".join(pairs[:32])


def fts_all(text: str) -> str:
    """An FTS5 query for passages with every topic word of one text; empty for fewer than two such words."""
    words = list(dict.fromkeys(w for w in _words(text) if len(w) > 1 and w not in STOP_WORDS))
    return " AND ".join(f'"{w}"' for w in words[:16]) if len(words) > 1 else ""


def rrf(*rankings: list[int], k: int = 60) -> list[int]:
    """Reciprocal-rank fusion of several ranked id lists."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank + 1)
    return sorted(scores, key=scores.get, reverse=True)


MAX_OUTPUT = 12000  # characters of tool output returned to the model
USER_AGENT = "local-library/0.1 (personal research assistant)"


def log(msg: str) -> None:
    """On a stdio MCP server stdout belongs to the protocol: logs go to stderr."""
    print(msg, file=sys.stderr, flush=True)


def truncate(text: str, limit: int = MAX_OUTPUT) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n...[{len(text) - limit} characters truncated]"


RUNNING_EDGE = 3  # lines at the top and at the bottom of a page where running heads and footers sit


def _running_key(line: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", line)).strip().lower()


def _edge_lines(lines: list[str]) -> set[int]:
    filled = [i for i, ln in enumerate(lines) if ln.strip()]
    return set(filled[:RUNNING_EDGE] + filled[-RUNNING_EDGE:])


def running_lines(pages: list[str]) -> dict[str, int]:
    """A PDF's running heads and footers: lines of two or more words among the first or last RUNNING_EDGE lines
    of at least a fifth of the pages (and of three), with numbers ignored ("Copyright ... 2021 v2.0", a book's
    title, a licence note). They say nothing about the page, but match every search for their words. Returns
    each line's key with the page (from 1) where it first occurs; page numbers, equation numbers and one-word
    lines ("Exercises") are not running lines."""
    first: dict[str, int] = {}
    counts: dict[str, int] = {}
    for page_no, text in enumerate(pages, 1):
        lines = text.splitlines()
        for key in {_running_key(lines[i]) for i in _edge_lines(lines)}:
            counts[key] = counts.get(key, 0) + 1
            first.setdefault(key, page_no)
    limit = max(3, len(pages) // 5)
    return {k: first[k] for k, n in counts.items() if n >= limit and len(re.findall(r"[^\W\d_]{2,}", k)) >= 2}


def strip_running_lines(pages: list[str], running: dict[str, int] | None = None, start: int = 1) -> list[str]:
    """Pages (numbered from `start`) without their running lines (running_lines of these pages if not given).
    A running line stays on the page where it first occurs, so a chapter's opening page keeps its title."""
    running = running_lines(pages) if running is None else running
    if not running:
        return pages
    out = []
    for page_no, text in enumerate(pages, start):
        lines = text.splitlines()
        edge = _edge_lines(lines)
        kept = [ln for i, ln in enumerate(lines) if i not in edge or running.get(_running_key(ln), page_no) == page_no]
        out.append("\n".join(kept))
    return out


def http_get(url: str, timeout: float = 30) -> bytes:
    import urllib.request  # on first use: it takes ~50 ms to load, which a keyword search never needs

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


# -- embeddings -------------------------------------------------------------------


DEFAULT_EMBED_MODEL = "default"  # Unsloth Studio: the embedding model set up in its settings
DEFAULT_QUERY_TASK = "Given a search query, retrieve relevant passages that answer the query"


def default_query_task(model: str) -> str:
    """Qwen3-Embedding expects an instruction before queries (documents are embedded as they are). The server's
    "default" embedding model is taken to be the recommended Qwen3-Embedding too."""
    return DEFAULT_QUERY_TASK if "qwen3-embedding" in model.lower() or model == DEFAULT_EMBED_MODEL else ""


class Embedder:
    """Embeddings from the /v1/embeddings endpoint of an OpenAI-compatible server.

    The server is LOCAL_LIBRARY_EMBED_BASE_URL, else LOCAL_LIBRARY_BASE_URL; LOCAL_LIBRARY_API_KEY is sent with each request.
    Use a multilingual embedding model (e.g. Qwen3-Embedding-0.6B) so Turkish queries match English passages.
    If the endpoint is unreachable, `available` turns False and callers fall back to keyword (BM25) search.

    Queries get the instruction `LOCAL_LIBRARY_EMBED_QUERY_TASK` (default: a retrieval instruction for
    Qwen3-Embedding models, none for other models; set it to an empty string to turn it off).
    """

    def __init__(
        self, base_url: str | None = None, model: str | None = None, timeout: float = 120, api_key: str | None = None
    ):
        base_url = (
            base_url or os.environ.get("LOCAL_LIBRARY_EMBED_BASE_URL") or os.environ.get("LOCAL_LIBRARY_BASE_URL")
        )
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get("LOCAL_LIBRARY_API_KEY", "")
        self.model = model or os.environ.get("LOCAL_LIBRARY_EMBED_MODEL") or DEFAULT_EMBED_MODEL
        task = os.environ.get("LOCAL_LIBRARY_EMBED_QUERY_TASK")
        self.query_task = default_query_task(self.model) if task is None else task
        self.timeout = timeout
        self.available = True

    def embed(self, texts: list[str], query: bool = False) -> np.ndarray | None:
        if not self.available or not texts:
            return None
        if query and self.query_task:
            texts = [f"Instruct: {self.query_task}\nQuery: {t}" for t in texts]
        body = json.dumps({"model": self.model, "input": texts}).encode()
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        import urllib.error
        import urllib.request

        req = urllib.request.Request(f"{self.base_url}/embeddings", data=body, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read())
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError):
            self.available = False
            return None
        vectors = [item["embedding"] for item in sorted(data["data"], key=lambda d: d["index"])]
        np = load_numpy()
        return normalize(np.asarray(vectors, dtype=np.float32))


class HashEmbedder(Embedder):
    """Deterministic bag-of-words embedder for tests (LOCAL_LIBRARY_EMBED_BACKEND=hash). Not semantic."""

    model = "hash"
    query_task = ""

    def __init__(self, dim: int = 256):
        self.dim = dim
        self.available = True

    def embed(self, texts: list[str], query: bool = False) -> np.ndarray:
        np = load_numpy()
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            for w in re.findall(r"\w+", text.lower()):
                out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1.0
        return normalize(out)


def normalize(m: np.ndarray) -> np.ndarray:
    np = load_numpy()
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


def make_embedder(env: dict[str, str] | None = None) -> Embedder:
    """The embedder this process's environment asks for; `env` (e.g. the library server's of an mcp.json) wins."""
    env = {**os.environ, **(env or {})}
    backend = env.get("LOCAL_LIBRARY_EMBED_BACKEND", "server").lower()  # server (also the older "lmstudio"), none, hash
    if backend == "hash":
        return HashEmbedder()
    url = env.get("LOCAL_LIBRARY_EMBED_BASE_URL") or env.get("LOCAL_LIBRARY_BASE_URL")
    e = Embedder(url, env.get("LOCAL_LIBRARY_EMBED_MODEL"), api_key=env.get("LOCAL_LIBRARY_API_KEY", ""))
    if backend == "none":
        e.available = False
    return e


def stored_embedding_model(conn: sqlite3.Connection, embedder: Embedder) -> str | None:
    """Record which model produced the vectors in this database. Returns the recorded model when it differs from
    the embedder's: vectors of different models are not comparable, so callers must not mix them."""
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    row = conn.execute("SELECT value FROM meta WHERE key = 'embedding_model'").fetchone()
    if row is None:
        set_embedding_model(conn, embedder.model)
        return None
    return row["value"] if row["value"] != embedder.model else None


def set_embedding_model(conn: sqlite3.Connection, model: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('embedding_model', ?)", (model,))
    conn.commit()


def to_blob(v: np.ndarray) -> bytes:
    return v.astype(load_numpy().float16).tobytes()


def from_blob(b: bytes) -> np.ndarray:
    np = load_numpy()
    return np.frombuffer(b, dtype=np.float16).astype(np.float32)


# -- Jupyter notebooks -------------------------------------------------------------


def notebook_json(cells: list[dict], title: str = "") -> dict:
    """Build an nbformat-v4 notebook from executed cells.

    Each cell: {"code": str, "stdout": str, "results": [str], "error": str | None, "figures_png": [base64]}.
    """

    def lines(text: str) -> list[str]:
        return text.splitlines(keepends=True)

    nb_cells = []
    if title:
        nb_cells.append({"cell_type": "markdown", "metadata": {}, "source": lines(f"# {title}\n")})
    for count, cell in enumerate(cells, 1):
        outputs = []
        if cell.get("stdout"):
            outputs.append({"output_type": "stream", "name": "stdout", "text": lines(cell["stdout"])})
        for result in cell.get("results", []):
            outputs.append(
                {
                    "output_type": "execute_result",
                    "execution_count": count,
                    "metadata": {},
                    "data": {"text/plain": lines(result)},
                }
            )
        for png in cell.get("figures_png", []):
            outputs.append({"output_type": "display_data", "metadata": {}, "data": {"image/png": png}})
        if cell.get("error"):
            outputs.append(
                {
                    "output_type": "error",
                    "ename": "Error",
                    "evalue": cell["error"].splitlines()[-1] if cell["error"] else "",
                    "traceback": cell["error"].splitlines(),
                }
            )
        nb_cells.append(
            {
                "cell_type": "code",
                "execution_count": count,
                "metadata": {},
                "source": lines(cell["code"]),
                "outputs": outputs,
            }
        )
    return {
        "cells": nb_cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def write_notebook(path: Path, cells: list[dict], title: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    nb = notebook_json(cells, title)
    for i, cell in enumerate(nb["cells"]):
        cell["id"] = f"cell-{i}"
    path.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
