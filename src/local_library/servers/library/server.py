"""Library MCP server: everything the model can look up.

Tools:
  search_library  passages from your library (LOCAL_LIBRARY_DIR), offline arXiv abstracts and, on request, ZIM archives;
                  scope limits it to some folders of the library
  read_library    pages of a library file, or a search hit with its neighbours
  wikipedia     a Wikipedia article (or one section) from the offline archives, online as fallback
  docs          offline programming documentation (DevDocs archives)
  search_arxiv  arXiv online search;  read_arxiv  pages of an arXiv paper

Search index (SQLite in <library>/.local-library/library.sqlite): text chunked per page with an FTS5 (BM25) index, plus
embeddings from the model server when it has an embedding model (LOCAL_LIBRARY_EMBED_BACKEND=none turns them off).
LOCAL_LIBRARY_DIR is indexed automatically: changed files are picked up on the next search (a large first index is
spread over several searches; `local-library index` does it in one go). Zotero, BibTeX and arXiv metadata are added with
`local-library index`. ZIM archives are too large to index fully: a search with sources=zim fetches candidate articles
through each archive's own full-text index and caches their sections. BM25 rankings (any word, words side by side,
all words; with English word stems) and the embedding ranking are merged with reciprocal-rank fusion, then
optionally re-ranked with a cross-encoder (LOCAL_LIBRARY_RERANK_MODEL). Tables of contents and indexes go last, and one
file has at most PER_DOC hits in a row.

Environment:
  LOCAL_LIBRARY_DIR           your PDF / .md / .txt files (default ~/local-library); also holds the index
  LOCAL_LIBRARY_ZIM_DIR           ZIM folders and/or files, separated by os.pathsep (default ~/wiki-zim)
  LOCAL_LIBRARY_BASE_URL          model server (default http://localhost:8888/v1); LOCAL_LIBRARY_EMBED_BASE_URL for
                             embeddings from another one; LOCAL_LIBRARY_API_KEY is sent with each request
  LOCAL_LIBRARY_EMBED_MODEL       embedding model id on the server (default "default": Unsloth Studio's own)
  LOCAL_LIBRARY_EMBED_QUERY_TASK  instruction put before queries (default: one for Qwen3-Embedding models)
  LOCAL_LIBRARY_RERANK_MODEL      optional cross-encoder, e.g. BAAI/bge-reranker-v2-m3 (local path or cache)

Vectors are only comparable within one embedding model: the model is recorded in the database, and after a
model change semantic ranking is off (keyword search still works) until `local-library index --reembed`.

Run:  local-library-mcp            (MCP server, stdio)
      local-library index              (index LOCAL_LIBRARY_DIR now; see --help for Zotero, BibTeX, arXiv)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from local_library import load_numpy
from local_library.servers.common import (
    NOTEBOOKS,
    connect,
    data_dir,
    from_blob,
    fts_all,
    fts_phrases,
    fts_query,
    library_dir,
    make_embedder,
    rrf,
    running_lines,
    set_embedding_model,
    stored_embedding_model,
    strip_running_lines,
    to_blob,
    truncate,
)
from local_library.servers.common import (
    zim_paths as configured_zim_paths,
)
from local_library.servers.library import arxiv, importers, zim
from local_library.servers.library.zim import html_sections

if TYPE_CHECKING:
    from local_library.servers.common import FastMCP

CHUNK_CHARS = 2000
CHUNK_OVERLAP = 200
TEXT_SUFFIXES = {".pdf", ".md", ".txt"}
META_COLUMNS = ("authors", "year", "doi", "url", "citekey")
# `sources` names accepted by search -> doc kinds ("pdf" is the old name of "library")
LIBRARY_KINDS = {"pdf", "text", "bib"}
SOURCE_KINDS = {"library": LIBRARY_KINDS, "pdf": LIBRARY_KINDS, "zim": {"zim"}, "arxiv": {"arxiv"}}
AUTO_INDEX_EVERY = 30  # seconds between checks of LOCAL_LIBRARY_DIR for changed files
AUTO_INDEX_BUDGET = 20  # seconds of indexing per search; a large first index continues on later searches

# porter: "operators" also finds "operator", "inequalities" finds "inequality" (the books are mostly English)
FTS_TOKENIZER = "porter unicode61 remove_diacritics 2"
PER_DOC = 3  # hits of one file in a row at most; more of it follow the other files' hits
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS docs (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    kind TEXT NOT NULL,              -- pdf | text | zim
    title TEXT,
    mtime REAL, size INTEGER,
    indexed_at REAL,
    running TEXT                     -- JSON: a PDF's running heads and footers, see running_lines
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
    ord INTEGER NOT NULL,
    locator TEXT,
    text TEXT NOT NULL,
    embedding BLOB
);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id, ord);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, tokenize='{FTS_TOKENIZER}');
"""


def chunk_text(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split text into overlapping chunks, preferring paragraph/sentence boundaries."""
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= size:
        return [text] if text else []
    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(text.rfind("\n\n", start, end), text.rfind(". ", start, end))
            if cut > start + size // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def library_files(root: Path) -> list[tuple[Path, os.stat_result]]:
    """The PDF, Markdown and text files under `root` with their size and modification time, sorted by path.
    os.scandir reads both from the directory listing on Windows, so an unchanged library is checked without a
    system call per file (Path.rglob with is_file and stat made two). Hidden folders (.local-library with the index,
    .git, ...) are skipped."""
    files, folders = [], [root]
    while folders:
        with os.scandir(folders.pop()) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    if not entry.name.startswith("."):
                        folders.append(Path(entry.path))
                elif os.path.splitext(entry.name)[1].lower() in TEXT_SUFFIXES and entry.is_file():
                    files.append((Path(entry.path), entry.stat()))
    return sorted(files, key=lambda f: f[0])


class Library:
    def __init__(self, db_path: Path | None = None, zim_paths: list[str] | None = None, embedder=None):
        self.db_path = db_path or data_dir() / "library.sqlite"
        self.conn = connect(self.db_path)
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self._update_fts()
        existing = {r["name"] for r in self.conn.execute("PRAGMA table_info(docs)")}
        for column in (*META_COLUMNS, "running"):
            if column not in existing:
                self.conn.execute(f"ALTER TABLE docs ADD COLUMN {column} TEXT")
        self.embedder = embedder or make_embedder()
        self.stale_model = stored_embedding_model(self.conn, self.embedder)
        if self.stale_model:
            print(
                f"warning: library vectors come from {self.stale_model!r}, not {self.embedder.model!r}; "
                "semantic ranking is off until `local-library index --reembed`",
                file=sys.stderr,
            )
        if zim_paths is None:
            zim_paths = [str(p) for p in configured_zim_paths()]
        self.zim_files = self._expand_zims(zim_paths)
        self._archives: dict[str, object] = {}
        self._reranker = None
        self._reranker_tried = False
        self._auto_checked = 0.0
        self.auto_pending = 0  # library files still waiting for the automatic index

    # -- storage -------------------------------------------------------------

    def _update_fts(self) -> None:
        """Rebuild the keyword index of an older database with the current tokenizer (a few seconds)."""
        row = self.conn.execute("SELECT sql FROM sqlite_master WHERE name = 'chunks_fts'").fetchone()
        if FTS_TOKENIZER in row["sql"]:
            return
        print("rebuilding the keyword index (once) ...", file=sys.stderr)
        self.conn.execute("DROP TABLE chunks_fts")
        self.conn.executescript(SCHEMA)
        self.conn.execute("INSERT INTO chunks_fts (rowid, text) SELECT id, text FROM chunks")
        self.conn.commit()

    @staticmethod
    def _expand_zims(paths: list[str]) -> list[Path]:
        files = []
        for p in paths:
            p = Path(p).expanduser()
            if p.is_dir():
                files += sorted(p.rglob("*.zim"))
            elif p.suffix == ".zim" and p.is_file():
                files.append(p)
        return files

    def _upsert_doc(self, path: str, kind: str, title: str, mtime=None, size=None, meta: dict | None = None) -> int:
        meta = meta or {}
        values = ["; ".join(meta["authors"]) if isinstance(meta.get("authors"), list) else meta.get("authors")]
        values += [meta.get(c) for c in META_COLUMNS[1:]]
        row = self.conn.execute("SELECT id FROM docs WHERE path = ?", (path,)).fetchone()
        if row:
            self._delete_chunks(row["id"])
            self.conn.execute(
                f"UPDATE docs SET kind=?, title=?, mtime=?, size=?, indexed_at=?, "
                f"{', '.join(f'{c} = COALESCE(?, {c})' for c in META_COLUMNS)} WHERE id=?",
                (kind, title, mtime, size, time.time(), *values, row["id"]),
            )
            return row["id"]
        cur = self.conn.execute(
            f"INSERT INTO docs (path, kind, title, mtime, size, indexed_at, {', '.join(META_COLUMNS)}) "
            f"VALUES (?, ?, ?, ?, ?, ?, {', '.join('?' * len(META_COLUMNS))})",
            (path, kind, title, mtime, size, time.time(), *values),
        )
        return cur.lastrowid

    def _delete_chunks(self, doc_id: int) -> None:
        ids = [r["id"] for r in self.conn.execute("SELECT id FROM chunks WHERE doc_id = ?", (doc_id,))]
        self.conn.executemany("DELETE FROM chunks_fts WHERE rowid = ?", [(i,) for i in ids])
        self.conn.execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))

    def _add_chunks(self, doc_id: int, items: list[tuple[str, str]]) -> int:
        """items: (locator, text). Embeds in batches when an embedder is available."""
        ord_ = 0
        for batch_start in range(0, len(items), 32):
            batch = items[batch_start : batch_start + 32]
            vectors = None if self.stale_model else self.embedder.embed([t for _, t in batch])
            for i, (locator, text) in enumerate(batch):
                blob = to_blob(vectors[i]) if vectors is not None else None
                cur = self.conn.execute(
                    "INSERT INTO chunks (doc_id, ord, locator, text, embedding) VALUES (?, ?, ?, ?, ?)",
                    (doc_id, ord_, locator, text, blob),
                )
                self.conn.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?, ?)", (cur.lastrowid, text))
                ord_ += 1
        self.conn.commit()
        return ord_

    # -- PDFs and text files -------------------------------------------------

    def index_folder(self, folder: str, force: bool = False, budget: float | None = None, progress=None) -> dict:
        """Index new and changed files under a folder; unchanged files are skipped, deleted ones removed.
        With `budget` (seconds) it stops after the first file that exceeds it and reports the rest as `pending`.
        `progress(done, total, name)` is called before each file."""
        root = Path(folder).expanduser().resolve()
        if not root.is_dir():
            raise ValueError(f"Not a folder: {folder}")
        stats = {"indexed": 0, "unchanged": 0, "failed": 0, "chunks": 0, "removed": 0, "pending": 0}
        started = time.monotonic()
        seen = set()
        files = library_files(root)
        known = {
            r["path"]: r
            for r in self.conn.execute("SELECT path, mtime, size FROM docs WHERE path LIKE ?", (f"{root}{os.sep}%",))
        }
        for done, (path, st) in enumerate(files):
            if progress:
                progress(done, len(files), path.relative_to(root).as_posix())
            seen.add(str(path))
            row = known.get(str(path))
            if row and not force and row["mtime"] == st.st_mtime and row["size"] == st.st_size:
                stats["unchanged"] += 1
                continue
            if budget is not None and stats["indexed"] and time.monotonic() - started > budget:
                stats["pending"] += 1
                continue
            try:
                items, title, running = self._extract(path)
            except Exception as e:  # corrupt or encrypted file
                print(f"skip {path}: {e}", file=sys.stderr)
                stats["failed"] += 1
                continue
            kind = "pdf" if path.suffix.lower() == ".pdf" else "text"
            doc_id = self._upsert_doc(str(path), kind, title, st.st_mtime, st.st_size)
            self._set_running(doc_id, running)
            stats["chunks"] += self._add_chunks(doc_id, items)
            stats["indexed"] += 1
            self.conn.commit()
        # drop files that were deleted from this folder
        for row in self.conn.execute(
            "SELECT id, path FROM docs WHERE kind IN ('pdf', 'text') AND path LIKE ?", (f"{root}{os.sep}%",)
        ).fetchall():
            if row["path"] not in seen:
                self._delete_chunks(row["id"])
                self.conn.execute("DELETE FROM docs WHERE id = ?", (row["id"],))
                stats["removed"] += 1
        self.conn.commit()
        stats["embedded_later"] = self.embed_missing()
        return stats

    def ensure_library(self) -> None:
        """Pick up new and changed files in LOCAL_LIBRARY_DIR (checked at most every AUTO_INDEX_EVERY seconds)."""
        root = library_dir()
        if not root.is_dir() or (time.monotonic() - self._auto_checked < AUTO_INDEX_EVERY and not self.auto_pending):
            return
        stats = self.index_folder(str(root), budget=AUTO_INDEX_BUDGET)
        self._auto_checked = time.monotonic()
        self.auto_pending = stats["pending"]

    def read_file(self, file: str, page: int = 1, pages: int = 2) -> str:
        """Pages of a library file: real pages for PDFs, ~3000-character parts for text files. `file` is a path
        relative to LOCAL_LIBRARY_DIR or an indexed path, as search shows it; nothing else can be read."""
        root = library_dir().resolve()
        candidate = Path(file).expanduser()
        path = (candidate if candidate.is_absolute() else root / candidate).resolve()
        indexed = self.conn.execute("SELECT 1 FROM docs WHERE path = ?", (str(path),)).fetchone()
        if not path.is_file() or not (root in path.parents or indexed):
            raise FileNotFoundError(file)
        page, pages = max(page, 1), max(1, min(pages, 10))
        if path.suffix.lower() == ".pdf":
            row = self.conn.execute("SELECT running FROM docs WHERE path = ?", (str(path),)).fetchone()
            running = json.loads(row["running"]) if row and row["running"] else None
            return arxiv.read_pages(path, display_path(str(path)), page, pages, running=running)
        body = path.read_text(encoding="utf-8", errors="replace")
        parts = [body[i : i + 3000] for i in range(0, len(body), 3000)] or [""]
        total = len(parts)
        selected = [f"--- part {n} ---\n{parts[n - 1]}" for n in range(page, min(page + pages, total + 1))]
        more = f"\n\n[Read on: page={page + pages} of {total}]" if page + pages <= total else ""
        return truncate(f"{display_path(str(path))} ({total} parts)\n\n" + "\n\n".join(selected)) + more

    def embed_missing(self, batch: int = 32) -> int:
        """Embed chunks indexed while the embedding endpoint was unavailable."""
        done = 0
        while self.embedder.available and not self.stale_model:
            rows = self.conn.execute("SELECT id, text FROM chunks WHERE embedding IS NULL LIMIT ?", (batch,)).fetchall()
            if not rows:
                break
            vectors = self.embedder.embed([r["text"] for r in rows])
            if vectors is None:
                break
            self.conn.executemany(
                "UPDATE chunks SET embedding = ? WHERE id = ?",
                [(to_blob(v), r["id"]) for v, r in zip(vectors, rows, strict=True)],
            )
            self.conn.commit()
            done += len(rows)
        return done

    def reembed(self) -> int:
        """Drop all vectors and embed every chunk again with the current model (after a model change)."""
        if self.embedder.embed(["ping"]) is None:
            raise RuntimeError(
                f"Embedding model {self.embedder.model!r} is not reachable; load it on the model server first."
            )
        self.conn.execute("UPDATE chunks SET embedding = NULL")
        set_embedding_model(self.conn, self.embedder.model)
        self.stale_model = None
        return self.embed_missing()

    def index_records(self, records: list[dict], force: bool = False) -> dict:
        """Index reference records (from Zotero, BibTeX or arXiv metadata). A record with a PDF is
        indexed in full with its metadata; otherwise its title + abstract are indexed."""
        stats = {"indexed": 0, "unchanged": 0, "failed": 0, "chunks": 0, "abstract_only": 0}
        for rec in records:
            pdf = rec.get("pdf")
            try:
                if pdf:
                    st = pdf.stat()
                    row = self.conn.execute(
                        "SELECT mtime, size, citekey FROM docs WHERE path = ?", (str(pdf),)
                    ).fetchone()
                    if (
                        row
                        and not force
                        and row["mtime"] == st.st_mtime
                        and row["size"] == st.st_size
                        and row["citekey"]
                    ):
                        stats["unchanged"] += 1
                        continue
                    items, _, running = self._extract(pdf)
                    doc_id = self._upsert_doc(str(pdf), "pdf", rec["title"], st.st_mtime, st.st_size, rec)
                    self._set_running(doc_id, running)
                else:
                    text = "\n\n".join(t for t in (rec["title"], rec.get("abstract", "")) if t)
                    if not text.strip():
                        continue
                    if not force and self.conn.execute("SELECT 1 FROM docs WHERE path = ?", (rec["uid"],)).fetchone():
                        stats["unchanged"] += 1
                        continue
                    items = [("abstract", text)]
                    doc_id = self._upsert_doc(rec["uid"], rec["kind"], rec["title"], meta=rec)
                    stats["abstract_only"] += 1
            except Exception as e:
                print(f"skip {rec.get('uid')}: {e}", file=sys.stderr)
                stats["failed"] += 1
                continue
            stats["chunks"] += self._add_chunks(doc_id, items)
            stats["indexed"] += 1
        self.conn.commit()
        stats["embedded_later"] = self.embed_missing()
        return stats

    @staticmethod
    def _extract(path: Path) -> tuple[list[tuple[str, str]], str, dict[str, int]]:
        """A file's chunks, its title and, for a PDF, its running heads and footers (see running_lines)."""
        if path.suffix.lower() == ".pdf":
            import pymupdf

            items = []
            with pymupdf.open(path) as doc:
                title = (doc.metadata or {}).get("title") or path.stem
                pages = [page.get_text() for page in doc]
            running = running_lines(pages)
            for page_no, text in enumerate(strip_running_lines(pages, running), 1):
                for chunk in chunk_text(text):
                    items.append((f"page {page_no}", chunk))
            return items, title, running
        text = path.read_text(encoding="utf-8", errors="replace")
        return [(f"part {i}", c) for i, c in enumerate(chunk_text(text), 1)], path.stem, {}

    def _set_running(self, doc_id: int, running: dict[str, int]) -> None:
        self.conn.execute(
            "UPDATE docs SET running = ? WHERE id = ?", (json.dumps(running) if running else None, doc_id)
        )

    def textless(self, folder: str | Path | None = None) -> list[str]:
        """Indexed PDFs (under `folder`, if given) without any text: scans, which need OCR to be searched."""
        root = f"{Path(folder).expanduser().resolve()}{os.sep}%" if folder else "%"
        rows = self.conn.execute(
            """SELECT d.path FROM docs d WHERE d.kind = 'pdf' AND d.path LIKE ?
               AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.doc_id = d.id) ORDER BY d.path""",
            (root,),
        ).fetchall()
        return [r["path"] for r in rows]

    # -- ZIM -----------------------------------------------------------------

    def _archive(self, path: Path):
        shared = {name: archive for name, _, archive in zim.archives()}
        if path.stem in shared:
            return shared[path.stem]
        from libzim.reader import Archive  # an archive outside LOCAL_LIBRARY_ZIM_DIR (tests, explicit zim_paths)

        key = str(path)
        if key not in self._archives:
            self._archives[key] = Archive(path)
        return self._archives[key]

    def _zim_candidates(self, queries: list[str], per_query: int = 10) -> None:
        """Fetch candidate articles via each archive's full-text index and cache their chunks."""
        if not self.zim_files:
            return
        from libzim.search import Query, Searcher

        for zim_path in self.zim_files:
            archive = self._archive(zim_path)
            if not archive.has_fulltext_index:
                continue
            searcher = Searcher(archive)
            for q in queries:
                if not q.strip():
                    continue
                for entry_path in searcher.search(Query().set_query(q)).getResults(0, per_query):
                    key = f"{zim_path}::{entry_path}"
                    if self.conn.execute("SELECT 1 FROM docs WHERE path = ?", (key,)).fetchone():
                        continue
                    try:
                        entry = archive.get_entry_by_path(entry_path)
                        if entry.is_redirect:
                            entry = entry.get_redirect_entry()
                        item = entry.get_item()
                        raw = bytes(item.content).decode("utf-8", errors="replace")
                    except Exception:
                        continue
                    items = []
                    for heading, text in html_sections(raw):
                        for chunk in chunk_text(text):
                            items.append((heading or "intro", chunk))
                    if items:
                        doc_id = self._upsert_doc(key, "zim", entry.title)
                        self._add_chunks(doc_id, items)

    # -- search --------------------------------------------------------------

    def scope_folders(self, scope: str) -> list[Path]:
        """The folders of a comma-separated scope, e.g. "physics,mathematics" (the names are the user's own)."""
        return [self.scope_folder(s) for s in scope.split(",") if s.strip()]

    def scope_folder(self, scope: str) -> Path:
        """The folder of the library a search is limited to; ValueError for one that is not in it."""
        root = library_dir().resolve()
        folder = (root / scope.strip().strip("/\\")).resolve()
        if not folder.is_dir() and (root / NOTEBOOKS / scope.strip()).is_dir():  # the name of a notebook alone
            folder = (root / NOTEBOOKS / scope.strip()).resolve()
        if folder != root and root not in folder.parents:
            raise ValueError(f"{scope} is not a folder of the library")
        if not folder.is_dir():
            raise ValueError(f"no folder {scope} in the library")
        return folder

    def search(
        self, query: str, k: int = 8, sources: str = "library,arxiv", english_query: str = "", scope: str = ""
    ) -> list[dict]:
        """scope: folders of the library, separated by commas (a notebook); only their files are searched, and
        they are indexed first, so a file added a moment ago is found."""
        wanted = {s.strip().lower() for s in sources.split(",") if s.strip()} or {"library", "arxiv"}
        kinds = set().union(*(SOURCE_KINDS.get(w, {w}) for w in wanted))
        prefixes = [""]
        if scope.strip():
            folders = self.scope_folders(scope)
            for folder in folders:
                self.index_folder(str(folder))
            kinds, prefixes = set(LIBRARY_KINDS), [f"{folder}{os.sep}" for folder in folders]
        elif kinds & LIBRARY_KINDS:
            self.ensure_library()
        if "zim" in kinds:
            self._zim_candidates([query, english_query])
        placeholders = ",".join("?" * len(kinds))
        # within the scope folders only (no scope: an empty prefix matches every path)
        within = "AND (" + " OR ".join(["substr(d.path, 1, ?) = ?"] * len(prefixes)) + ")"
        scoped = tuple(x for prefix in prefixes for x in (len(prefix), prefix))

        # 1) keyword rankings (BM25): any of the words; the words side by side; all words of the query, and all
        # of the English terms. A passage that is in several of them is about the topic, not only near it.
        keyword_rankings: list[list[int]] = []
        for match in (
            fts_query(query, english_query),
            fts_phrases(query, english_query),
            fts_all(query),
            fts_all(english_query),
        ):
            if match:
                keyword_rankings.append(
                    [
                        r["id"]
                        for r in self.conn.execute(
                            f"""SELECT c.id FROM chunks_fts f JOIN chunks c ON c.id = f.rowid
                                JOIN docs d ON d.id = c.doc_id
                                WHERE chunks_fts MATCH ? AND d.kind IN ({placeholders}) {within}
                                ORDER BY bm25(chunks_fts) LIMIT 50""",
                            (match, *kinds, *scoped),
                        )
                    ]
                )

        # 2) embedding ranking
        dense_ids: list[int] = []
        qtexts = [t for t in (query, english_query) if t.strip()]
        qvecs = None if self.stale_model else self.embedder.embed(qtexts, query=True)
        if qvecs is not None:
            qvec = qvecs.mean(axis=0)
            rows = self.conn.execute(
                f"""SELECT c.id, c.embedding FROM chunks c JOIN docs d ON d.id = c.doc_id
                    WHERE c.embedding IS NOT NULL AND d.kind IN ({placeholders}) {within}""",
                (*kinds, *scoped),
            ).fetchall()
            if rows:
                np = load_numpy()
                matrix = np.stack([from_blob(r["embedding"]) for r in rows])
                if matrix.shape[1] == qvec.shape[0]:
                    scores = matrix @ qvec
                    top = np.argsort(-scores)[:50]
                    dense_ids = [rows[i]["id"] for i in top]

        ranked = rrf(*keyword_rankings, dense_ids)[: max(k * 3, 20)]
        hits = [self._chunk(cid) for cid in ranked]
        hits = self._rerank(query if not english_query else f"{query} / {english_query}", hits)
        # tables of contents and indexes match many words but say nothing: after the passages
        hits = [h for h in hits if not is_navigation(h["text"])] + [h for h in hits if is_navigation(h["text"])]
        return spread(hits, PER_DOC)[:k]

    def _rerank(self, query: str, hits: list[dict]) -> list[dict]:
        model_name = os.environ.get("LOCAL_LIBRARY_RERANK_MODEL")
        if not model_name or len(hits) < 2:
            return hits
        if not self._reranker_tried:
            self._reranker_tried = True
            try:
                load_numpy()  # with one OpenBLAS thread, before sentence-transformers loads it
                from sentence_transformers import CrossEncoder

                self._reranker = CrossEncoder(model_name)
            except Exception as e:
                print(f"reranker disabled: {e}", file=sys.stderr)
        if self._reranker is None:
            return hits
        scores = self._reranker.predict([(query, h["text"]) for h in hits])
        return [h for _, h in sorted(zip(scores, hits, strict=True), key=lambda p: -p[0])]

    def _chunk(self, chunk_id: int) -> dict:
        row = self.conn.execute(
            f"""SELECT c.id, c.doc_id, c.ord, c.locator, c.text, d.path, d.kind, d.title, {", ".join("d." + c for c in META_COLUMNS)}
               FROM chunks c JOIN docs d ON d.id = c.doc_id WHERE c.id = ?""",
            (chunk_id,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown chunk id {chunk_id}")
        return dict(row)

    def read_chunk_pages(self, chunk_id: int, page: int, pages: int) -> str:
        """The pages of a chunk's PDF counted from the chunk's own page (page 1 = that page); for anything else
        (a text file, a ZIM article) the passage with the passages around it."""
        hit = self._chunk(chunk_id)
        number = re.fullmatch(r"page (\d+)", hit["locator"] or "")
        if hit["kind"] != "pdf" or not number:
            return format_hit(self.read_chunk(chunk_id, neighbors=1), max_chars=None)
        offset = int(number.group(1)) - 1
        text = self.read_file(hit["path"], offset + max(page, 1), pages)
        # The page to go on with, counted from the chunk's page like the request, so the same chunk id can go on
        return re.sub(
            r"(\[Read on: |Go on with )page=(\d+)(?: of \d+)?",
            lambda m: f"{m.group(1)}chunk {chunk_id} page={int(m.group(2)) - offset}",
            text,
        )

    def read_chunk(self, chunk_id: int, neighbors: int = 1) -> dict:
        """The chunk with `neighbors` chunks on each side; next_id is the chunk after them (None at the end)."""
        hit = self._chunk(chunk_id)
        rows = self.conn.execute(
            "SELECT text FROM chunks WHERE doc_id = ? AND ord BETWEEN ? AND ? ORDER BY ord",
            (hit["doc_id"], hit["ord"] - neighbors, hit["ord"] + neighbors),
        ).fetchall()
        hit["text"] = "\n\n".join(r["text"] for r in rows)
        after = self.conn.execute(
            "SELECT id FROM chunks WHERE doc_id = ? AND ord > ? ORDER BY ord LIMIT 1",
            (hit["doc_id"], hit["ord"] + neighbors),
        ).fetchone()
        hit["next_id"] = after["id"] if after else None
        return hit

    def status(self) -> dict:
        rows = self.conn.execute(
            """SELECT d.kind, COUNT(DISTINCT d.id) AS docs, COUNT(c.id) AS chunks,
                      SUM(c.embedding IS NOT NULL) AS embedded
               FROM docs d LEFT JOIN chunks c ON c.doc_id = d.id GROUP BY d.kind"""
        ).fetchall()
        return {
            "db": str(self.db_path),
            "by_kind": [dict(r) for r in rows],
            "zim_archives": [str(z) for z in self.zim_files],
            "embedding_model": getattr(self.embedder, "model", None),
            "stale_vectors_from": self.stale_model,
            "embeddings_available": self.embedder.embed(["ping"]) is not None,
            "pdfs_without_text": [display_path(p) for p in self.textless()],
        }


_PAGE_NUMBER_AT_END = re.compile(r"(\.\s*){3,}\d+\s*$|\s\d{1,4}\s*$|,\s*\d{1,4}(–\d+)?\s*$")


def is_navigation(text: str) -> bool:
    """A table of contents or an index page: most lines end in a page number, or dotted leaders."""
    lines = [line for line in text.split("\n") if line.strip()]
    if not lines:
        return True
    ending_in_number = sum(bool(_PAGE_NUMBER_AT_END.search(line)) for line in lines)
    return ending_in_number / len(lines) > 0.4 or text.count(". . .") >= 4


def spread(hits: list[dict], per_doc: int) -> list[dict]:
    """At most per_doc hits of one file in a row: the rest of its hits follow the hits of the other files."""
    seen: dict[str, int] = {}
    first, later = [], []
    for h in hits:
        seen[h["path"]] = seen.get(h["path"], 0) + 1
        (first if seen[h["path"]] <= per_doc else later).append(h)
    return first + later


def display_path(path: str) -> str:
    """Library files relative to LOCAL_LIBRARY_DIR with `/` (what `read` accepts, also from bash on Windows), other
    paths unchanged."""
    try:
        return Path(path).resolve().relative_to(library_dir().resolve()).as_posix()
    except ValueError:
        return path


def format_hit(hit: dict, max_chars: int | None = 700) -> str:
    if hit["kind"] == "zim":
        source = Path(hit["path"].split("::")[0]).stem
    elif hit["kind"] in LIBRARY_KINDS:
        source = display_path(hit["path"])
    else:
        source = hit["path"]
    text = hit["text"]
    if max_chars and len(text) > max_chars:
        text = text[:max_chars].rstrip() + " …"
    meta = ""
    if hit.get("authors") or hit.get("year"):
        meta = f"by: {hit.get('authors') or 'unknown'} ({hit.get('year') or 'n.d.'})"
        for key in ("doi", "url", "citekey"):
            if hit.get(key):
                meta += f" | {key}: {hit[key]}"
        meta += "\n"
    after = f"\n\n[Read on: chunk {hit['next_id']}]" if hit.get("next_id") and max_chars is None else ""
    return (
        f"[chunk {hit['id']}] {hit['kind']} | {hit['title']} | {hit['locator']}\n{meta}source: {source}\n{text}{after}"
    )


def search_text(
    lib: Library, query: str, english_query: str = "", sources: str = "library,arxiv", k: int = 8, scope: str = ""
) -> str:
    """search_library's answer as text, shared by the MCP tool and the command line."""
    try:
        hits = lib.search(query, k=max(1, min(k, 20)), sources=sources, english_query=english_query, scope=scope)
    except ValueError as e:
        return f"Error: {e}"
    note = (
        f"\n\n(Note: {lib.auto_pending} library files are not indexed yet; they are added on the next searches.)"
        if lib.auto_pending
        else ""
    )
    if not hits:
        return "No matches. Try other terms or an English query." + note
    return "\n\n---\n\n".join(format_hit(h) for h in hits) + note


def read_text(lib: Library, source: str | int, page: int = 1, pages: int = 2) -> str:
    """read_library's answer: a chunk with the passages around it, or pages of a file."""
    ref = str(source).strip().removeprefix("chunk").strip()
    try:
        if ref.isdigit():
            if (page, pages) == (1, 2):
                return format_hit(lib.read_chunk(int(ref), neighbors=1), max_chars=None)
            return lib.read_chunk_pages(int(ref), page, pages)
        return lib.read_file(str(source), page, pages)
    except (FileNotFoundError, ValueError):
        return f"Not found: {source}. Pass a chunk id or a source path exactly as search shows it."


def build_server(library: Library | None = None) -> FastMCP:
    from local_library.servers.common import FastMCP  # here, not at the top: the command line does not load mcp

    lib = library or Library()
    mcp = FastMCP(
        "library",
        instructions=(
            "Everything the model can look up: the user's own library, offline Wikipedia and documentation, arXiv. "
            "Queries may be in any language; pass English key terms in english_query for best recall."
        ),
    )

    @mcp.tool()
    def search_library(
        query: str, english_query: str = "", sources: str = "library,arxiv", k: int = 8, scope: str = ""
    ) -> str:
        """Find passages about a topic in the user's own library (books, lecture notes, papers) and in the offline
        arXiv abstracts. Use this before answering from memory.

        query: the question or topic, any language.
        english_query: English key terms (recommended when the query is not English; most sources are English).
        sources: comma-separated subset of library, arxiv, zim. zim searches inside the offline Wikipedia and
        documentation archives (slower); for a known Wikipedia article use the wikipedia tool instead.
        Each hit shows a chunk id, title, page and source; read either with read_library. Authors, year, DOI and
        citekey are shown when known: copy them when you cite.
        scope: folders of the library separated by commas, e.g. "quantum-mechanics,cosmology": only their files
        are searched and sources is ignored. Empty: everything in sources.
        """
        return search_text(lib, query, english_query, sources, k, scope)

    @mcp.tool()
    def read_library(source: str | int, page: int = 1, pages: int = 2) -> str:
        """Read more of something search_library found.

        source: a chunk id from a search hit (e.g. 123) to read that passage with the passages around it, or a
        file as shown after "source:" (e.g. "physics/Cosmology - David Tong.pdf") to read its pages page .. page + pages - 1.
        A chunk id of a PDF with page or pages reads that PDF from the chunk's page on (page 1 = the chunk's page,
        page 3 = two pages further), so a passage can be read on. A reply that does not reach the end ends with
        what to read next: [Read on: chunk N] or [Read on: page=P of T].
        """
        return read_text(lib, source, page, pages)

    mcp.tool()(zim.wikipedia)
    mcp.tool()(zim.docs)
    mcp.tool()(arxiv.search_arxiv)
    mcp.tool()(arxiv.read_arxiv)
    mcp.tool()(arxiv.read_pdf)
    return mcp


def main() -> None:
    build_server().run()


def index_main(argv: list[str] | None = None) -> None:
    """local-library index [folder] [--zotero DIR] [--bib FILE] [--arxiv JSONL] [--force] [--status] [--reembed]

    Without a folder or collection it indexes LOCAL_LIBRARY_DIR."""
    parser = argparse.ArgumentParser(
        prog="local-library index", description="Index documents and reference collections for semantic search"
    )
    parser.add_argument("folder", nargs="?", help="folder with PDF/.md/.txt files (default: LOCAL_LIBRARY_DIR)")
    parser.add_argument("--zotero", metavar="DIR", help="Zotero data folder (contains zotero.sqlite)")
    parser.add_argument("--bib", metavar="FILE", action="append", default=[], help=".bib file (repeatable)")
    parser.add_argument("--arxiv", metavar="JSONL", help="arXiv metadata JSONL (abstracts)")
    parser.add_argument("--categories", help="with --arxiv: comma-separated categories, e.g. hep-th,quant-ph")
    parser.add_argument("--since", default="", help="with --arxiv: only papers from this date (YYYY-MM-DD)")
    parser.add_argument("--force", action="store_true", help="re-index unchanged items too")
    parser.add_argument("--reembed", action="store_true", help="embed the library again with the current model")
    parser.add_argument("--status", action="store_true", help="show index status")
    args = parser.parse_args(argv)
    if args.reembed:
        print("library chunks re-embedded:", Library().reembed())
        return
    if args.status:
        print(Library().status())
        return
    if not (args.folder or args.zotero or args.bib or args.arxiv):
        args.folder = str(library_dir())
    lib = Library()
    if lib.embedder.embed(["ping"]) is None:
        print("warning: embedding endpoint unavailable; indexing for keyword search only", file=sys.stderr)
    if args.folder:
        print("folder:", lib.index_folder(args.folder, args.force))
        textless = lib.textless(args.folder)
        if textless:
            print(f"{len(textless)} PDFs have no text (scans? they need OCR, e.g. ocrmypdf, to be searched):")
            for path in textless:
                print("  " + display_path(path))
    if args.zotero:
        print("zotero:", lib.index_records(importers.from_zotero(args.zotero), args.force))
    for bib in args.bib:
        print(f"bib {bib}:", lib.index_records(importers.from_bibtex(bib), args.force))
    if args.arxiv:
        cats = [c.strip() for c in args.categories.split(",")] if args.categories else None
        records = importers.from_arxiv_jsonl(args.arxiv, cats, args.since)
        print(f"arxiv: {len(records)} records selected")
        print("arxiv:", lib.index_records(records, args.force))


if __name__ == "__main__":
    main()
