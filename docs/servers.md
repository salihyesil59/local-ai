# MCP servers

All servers are stdio MCP servers installed as commands: `local-library-mcp` (the `library` server),
`local-library-compute` and `local-library-documents`, in `.venv\Scripts\` on Windows and `.venv/bin/` on Linux.
They read the `LOCAL_LIBRARY_*` variables listed in the [README](../README.md#configuration). The `library` tools
are also on the command line (`local-library search`, `read`, `wiki`, `docs`; see the README). Each job is done by exactly one tool:

| Job | Tool |
|---|---|
| find passages in your library (and offline arXiv abstracts, ZIM archives) | `library` → `search_library` |
| read pages or a passage in context | `library` → `read_library` |
| a Wikipedia article or section | `library` → `wikipedia` |
| programming documentation | `library` → `docs` |
| arXiv online | `library` → `search_arxiv`, `read_arxiv` |
| calculations, units, algebra | `compute` → `python`, `check_units`, `solve` |
| a PDF or Word file from Markdown | `documents` → `make_pdf`, `make_docx` |

## library

[`src/local_library/servers/library`](../src/local_library/servers/library): everything the model can look up.

| Tool | Purpose |
|---|---|
| `search_library` | passages from your library (`LOCAL_LIBRARY_DIR`: PDF / .md / .txt, subfolders included, plus Zotero / BibTeX items) and offline arXiv abstracts; `sources=zim` also searches inside the offline Wikipedia and documentation archives. Any language, plus an optional `english_query`. `scope` limits it to folders of the library (comma separated). Hits show a chunk id, page and source, and authors / year / DOI / citekey when known |
| `read_library` | a hit with the passages around it (chunk id), or pages of a library file (`source` as a hit shows it); a reply that does not reach the end says what to read next (`[Read on: chunk M]`, `[Read on: page=P of T]`) |
| `wikipedia` | Wikipedia article in any language (`lang`: en, tr, de, ...) from the `wikipedia_*` ZIM archives (TeX formulas kept); online as fallback, `online=True` skips the archive for very recent topics |
| `docs` | offline programming documentation from the `devdocs_*` ZIM archives (Python, numpy, pandas, matplotlib, ...); code blocks keep their indentation |
| `search_arxiv` / `read_arxiv` | arXiv API search (`newest_first` for recent work) and PDF page reading; needs internet, PDFs are cached in `<library>\.local-library\cache\arxiv` |
| `read_pdf` | pages of any PDF file on this computer by its absolute path (a paper that is not in the library); `query` finds the pages that contain a term |

**Indexing.** `LOCAL_LIBRARY_DIR` is indexed automatically: a search first picks up new and changed files
(checked at most every 30 seconds; a large first index is spread over several searches, up to ~20 s each).
`local-library index` indexes it in one go, about 20 s for 560 files. Scanned PDFs have no text and need OCR first.
`local-library index` and `--status` list the PDFs without text. Running heads and footers that repeat on a PDF's
pages are left out of the index and of the pages `read_library` shows (the first one stays);
`local-library index --force` applies this to files indexed by an older version.
Other collections are added from the shell:

```powershell
local-library index                              # LOCAL_LIBRARY_DIR now
local-library index $HOME\papers                 # another folder
local-library index --zotero $HOME\Zotero        # Zotero library: PDFs + authors, year, DOI
local-library index --bib refs.bib               # BibTeX (linked PDFs in full, others by abstract)
local-library index --arxiv $HOME\local-library\.local-library\arxiv\metadata.jsonl --categories hep-th,quant-ph --since 2018-01-01
local-library index --status
```

On Linux the paths are `~/papers`, `~/Zotero`, ... The indexer runs in your shell, so set the `LOCAL_LIBRARY_*`
variables in the shell too if you changed them in `mcp.json` (the Terminal shortcut does this).

**Ranking.** Keyword search (SQLite FTS5 / BM25, English word stems: `operators` also finds `operator`) always
runs, as several rankings: passages with any of the words, with the words side by side (`"harmonic oscillator"`),
and with all topic words of the query or of `english_query`. With an embedding model, semantic ranking is added;
all are merged with reciprocal-rank fusion; optional cross-encoder re-ranking with `LOCAL_LIBRARY_RERANK_MODEL`
(e.g. `BAAI/bge-reranker-v2-m3`, extra `[rerank]`). Tables of contents and index pages come after the passages,
and one file has at most three hits in a row, so the hits come from several books. A database from an older
version gets its keyword index rebuilt once, on the first search (a few seconds). The example configs set `LOCAL_LIBRARY_EMBED_BACKEND=none`:
next to a 35B model an embedding model costs speed, and the model bridges languages itself through
`english_query`.

**ZIM archives** are too big to index fully. A search with `sources=zim` uses each archive's own full-text index
to fetch candidate articles, splits them into sections and caches those in the index.

**Sections.** `wikipedia` and `docs` cut pages at ~12,000 characters and take a `section` argument:

- Section markers are the page headings, plus every API entry in the docs (e.g. `pathlib.Path.glob`).
- `section` matches exactly, as a suffix (`glob`, `Path.glob`) or as a substring, and returns only that part.
- A truncated page ends with its section list, so the model can ask for the right part.
- `docs` jumps on its own when the query names an entry on a long page: `docs("pathlib.Path.glob")` returns that
  ~2,000-character entry instead of the first 12,000 characters of the 127,000-character `pathlib` page.
- An API entry keeps its own Notes / Examples and ends at the next entry.

In small archives (DevDocs) entries are also matched by path, because DevDocs titles a page after its last entry:
C's `printf` family is a page titled `sprintf_s`. DevDocs has no scipy or sympy, so read their docstrings with
`help()` in `python`.

**Where the data lives.** Everything is in SQLite files in the library's hidden folder `.local-library`; there
is no separate vector
database:

- `library.sqlite` has a `docs` table (files, ZIM articles, references) and a `chunks` table: each chunk's text,
  page and, with embeddings, its vector (float16, 2 KB per chunk for Qwen3-Embedding-0.6B). `chunks_fts` is the
  BM25 index.

**Changing the embedding model.** Vectors of different models are not comparable. Each database records the
model that produced its vectors (`meta` table). After a model change, semantic ranking turns off and keyword
search keeps working until `local-library index --reembed` embeds the library again. Qwen3-Embedding
expects a task instruction before queries; the servers add one automatically for it and for the server's
`default` embedding model (`LOCAL_LIBRARY_EMBED_QUERY_TASK`, empty turns it off).

**Where the embeddings come from.** `POST /embeddings` of `LOCAL_LIBRARY_EMBED_BASE_URL`, else `LOCAL_LIBRARY_BASE_URL`,
with `LOCAL_LIBRARY_API_KEY` as the bearer token, for the model `LOCAL_LIBRARY_EMBED_MODEL` (default `default`, the embedding
model Unsloth Studio is set up with).

## compute

[`src/local_library/servers/compute/server.py`](../src/local_library/servers/compute/server.py): reasoning you can check.

| Tool | Purpose |
|---|---|
| `python` | persistent Jupyter kernel: variables survive between calls; `np`, `scipy`, `sp` (sympy), `ureg` / `Q_` (pint) and `plt` preloaded; figures saved to `figures\` in the server's working folder. In the tools eval Python lifted GPQA physics from 55% to 79% |
| `check_units` | dimensional analysis: `check_units("G*M/r**2", {"G": "m^3/(kg*s^2)", "M": "kg", "r": "m"}, "m/s^2")` → OK / MISMATCH |
| `solve` | symbolic solving with sympy, returns plain text + LaTeX |
| `reset` | restart the kernel |
| `export_notebook` | save the cells run since the last reset as a Jupyter notebook (`.ipynb`) |

Code runs as your user in the folder the server was started in (the agent's project folder); it is not a
sandbox.


## documents

[`src/local_library/servers/documents/server.py`](../src/local_library/servers/documents/server.py): an answer as a file.

| Tool | Purpose |
|---|---|
| `make_pdf` | Markdown (headings, tables, code, LaTeX formulas) as a PDF in the server's working folder; `also_docx` adds a Word copy |
| `make_docx` | the same as a Word file; formulas become Word equations |

Needs [pandoc](https://pandoc.org) (`winget install JohnMacFarlane.Pandoc`), and for PDF a LaTeX engine (xelatex,
lualatex, pdflatex or tectonic).
