# local-ai

An offline library for local AI models and coding agents. It searches your own books and lecture notes (PDF, .md,
.txt), offline Wikipedia and offline programming documentation, without internet. Use it from the command line,
for example as a skill of a coding agent such as [pi](https://github.com/badlogic/pi-mono) or Claude Code, or as
MCP tool servers in any MCP client.

## Command line

```powershell
local-ai list                                          # what is available offline
local-ai search "quantum harmonic oscillator ladder operators"
local-ai search "Schrödinger denklemi" --en "Schrodinger equation"
local-ai search "Noether theorem" --sources library,zim   # also offline Wikipedia and docs (slower)
local-ai search "renormalization" --scope quantum-field-theory,particle-physics
local-ai read 1234                                     # a chunk id from a search hit, with the text around it
local-ai read 1234 --page 2                            # that hit's PDF, one page after the hit's page
local-ai read quantum-mechanics/griffiths.pdf --page 120 --pages 2
local-ai wiki "Navier-Stokes equations" --section "Incompressible flow"
local-ai wiki "Türev" --lang tr
local-ai docs "pathlib.Path.glob" --lib python
local-ai index                                         # index the library now (--help for Zotero, BibTeX, arXiv)
local-ai data status                                   # download / update ZIM archives and arXiv data (online)
```

- `search` hits show a chunk id, the title, the page and `source:`. Read on with `read <chunk id>`, or read pages
  of the file with `read <source> --page P`. A reply that does not reach the end of the file says what to read
  next: `[Read on: chunk M]` or `[Read on: chunk N page=3]`.
- `--scope` takes one or more folders of the library (as `list` shows them), separated by commas.
- `search` looks in the library by default; `--sources` adds `zim` (offline Wikipedia and docs) and `arxiv`
  (offline arXiv abstracts, after `local-ai data arxiv harvest` and `local-ai index --arxiv`).
- Most books are in English: with a question in another language, pass English key terms with `--en`.
- `wiki` uses the offline archive first and the online Wikipedia when it has no match (`--online` skips the
  archive). Everything else works without internet.
- The command line searches by keyword (`LOCAL_AI_EMBED_BACKEND=none`) unless you set another backend: an
  embedding model next to a large chat model costs memory and speed.
- Keyword search knows English word forms (`operators` also finds `operator`) and ranks passages that use the
  words together (`"Bell inequality"`) and that contain all of them first. Tables of contents and index pages come
  last, and one book has at most three hits in a row, so the hits come from several books.
- Running heads and footers of PDFs (a book's title or a copyright line on every page) are left out of the index
  and of the pages `read` shows, so they do not match every search for their words. An index from an older
  version keeps them until `local-ai index --force` (about two minutes for 664 files; embeddings are made again
  if a backend is set).
- `local-ai index` lists the PDFs that have no text: scans, which need OCR (e.g. `ocrmypdf`) before they can be
  searched.
- A search takes about 0.4 s once the files are in the OS cache (measured on Windows 11 with 664 files
  and 23 ZIM archives); the first one after a restart takes a few seconds. After an update from a version without
  word forms, the first search rebuilds the keyword index once (about 10 s for 45,000 passages).
- Output is plain text with `\n` line ends, also on Windows, and paths are written with `/`, so an agent can pass
  them to bash as they are.

### As a skill of a coding agent

A skill is a folder with a `SKILL.md` that tells the agent when and how to run a command. For pi, put this in
`~/.pi/agent/skills/local-library/SKILL.md` (with the path of your `local-ai.exe`):

````markdown
---
name: local-library
description: Search and read the user's offline library without internet: textbooks and lecture notes, offline Wikipedia and offline programming docs (Python, numpy, pandas, ...). Use before answering from memory on these topics, and for exact API details.
---

Run with the bash tool:

```bash
L=C:/Users/you/Github/ai/local-ai/.venv/Scripts/local-ai.exe
$L list                                              # library folders, Wikipedia archives, docs (--lib names)
$L search "quantum harmonic oscillator ladder operators"
$L search "Schrödinger denklemi" --en "Schrodinger equation"
$L search "renormalization" --scope quantum-field-theory,particle-physics
$L read 1234                                         # a chunk id from a search hit, with the text around it
$L read 1234 --page 2                                # that hit's PDF, one page after the hit's page
$L wiki "Navier-Stokes equations" --section "Incompressible flow"
$L docs "pandas.DataFrame.merge"
```

- With a question in another language pass English terms with `--en`: most books are English.
- To read on, run what the last line says: `[Read on: chunk M]` → `read M`, `[Read on: chunk N page=3]` →
  `read N --page 3`. Do not read the next chunk ids one by one: they overlap.
- Do not pipe the output through `head`: it is already cut to a useful size, and the last line says how to go on.
- Long `wiki` and `docs` pages end with their section list: ask for one with `--section`.
- Cite what you used: book title and page, or the article name.
````

Instead of the full path, the skill folder can hold a two-line shell script `library` with
`exec "C:/Users/you/Github/ai/local-ai/.venv/Scripts/local-ai.exe" "$@"`, and `SKILL.md` uses
`L=~/.pi/agent/skills/local-library/library`: then only the script knows where local-ai is installed.

## MCP servers

| Command | Server | Tools | For |
|---|---|---|---|
| `local-ai-library` | `library` | `search_library`, `read_library`, `wikipedia`, `docs`, `search_arxiv`, `read_arxiv`, `read_pdf` | Your library, offline Wikipedia & docs, arXiv |
| `local-ai-compute` | `compute` | `python` (persistent kernel), `check_units`, `solve`, `reset`, `export_notebook` | Calculations you can verify |
| `local-ai-documents` | `documents` | `make_pdf`, `make_docx` | An answer as a PDF or Word file |

[config/mcp.json.example](config/mcp.json.example) (Linux:
[config/mcp.linux.json.example](config/mcp.linux.json.example)) lists them for an MCP client; change the paths if
your folders differ. Details: [docs/servers.md](docs/servers.md).

## Setup (Windows)

Requirements: Python 3.10+ (3.13 recommended). All commands are for PowerShell.

```powershell
cd $HOME\Github\ai
git clone https://github.com/salihyesil59/local-ai
cd local-ai
py -3.13 -m venv .venv
.venv\Scripts\pip install -e ".[all]"
```

Use `".[dev]"` to also install the test and lint tools. Commands are installed in `.venv\Scripts\`
(`local-ai.exe`, `local-ai-library.exe`, …). Either call them with the full path or activate the environment
first with `.venv\Scripts\Activate.ps1`. If PowerShell blocks scripts, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

1. **Offline data:** put Kiwix ZIM archives (Wikipedia, DevDocs) into `LOCAL_AI_ZIM_DIR` (e.g.
   `C:\Users\you\wiki-zim`) and your PDFs into `LOCAL_AI_LIBRARY` (e.g. `C:\Users\you\local-ai-library`), or
   download them with `local-ai data`. See [docs/offline-data.md](docs/offline-data.md).
2. **Index** (optional): `local-ai index` indexes the library at once (~20 s for 560 files). Without it, searches
   index new and changed files as they go.
3. **Semantic ranking** (optional): needs an embedding model such as **Qwen3-Embedding-0.6B** on an
   OpenAI-compatible server (`LOCAL_AI_BASE_URL`, `LOCAL_AI_EMBED_MODEL`). Keyword search needs nothing else.

<details>
<summary><b>Setup on Linux</b></summary>

```bash
git clone https://github.com/salihyesil59/local-ai ~/local-ai && cd ~/local-ai
python3 -m venv .venv
.venv/bin/pip install -e ".[all]"
```

Commands are in `.venv/bin/` (no `.exe`). In path lists (`LOCAL_AI_ZIM_DIR`) use `:` instead of `;`. Everything
else is the same as on Windows.

</details>

## Configuration

The command line and the servers read the same environment variables (set them in your environment, or in
`mcp.json` → `env` for the servers). `%USERPROFILE%` is `C:\Users\<you>` on Windows; on Linux the defaults are
under `~`.

| Variable | Default | Used for |
|---|---|---|
| `LOCAL_AI_WORKSPACE` | `%USERPROFILE%\local-ai-workspace` | the search index, caches, outputs |
| `LOCAL_AI_LIBRARY` | `%USERPROFILE%\local-ai-library` | your PDF / .md / .txt files, indexed automatically |
| `LOCAL_AI_ZIM_DIR` | `%USERPROFILE%\wiki-zim` | ZIM folders and/or files, separated by `;` (Linux: `:`) |
| `LOCAL_AI_EMBED_BACKEND` | `server` (`none` on the command line) | `none` for keyword search only, `hash` in tests |
| `LOCAL_AI_BASE_URL` | `http://localhost:8888/v1` | OpenAI-compatible server for embeddings |
| `LOCAL_AI_API_KEY` | `local` | API key sent to that server |
| `LOCAL_AI_EMBED_MODEL` | `default` | embedding model id on that server |
| `LOCAL_AI_EMBED_BASE_URL` | `LOCAL_AI_BASE_URL` | server of the embedding model, when it is another one |
| `LOCAL_AI_EMBED_QUERY_TASK` | retrieval instruction for Qwen3-Embedding | instruction put before queries; empty turns it off |
| `LOCAL_AI_RERANK_MODEL` | | optional cross-encoder for `library` (extra `[rerank]`) |

Workspace layout:

```
library.sqlite          search index: chunks, BM25 (FTS5, English word stems) index, (optional) embedding vectors
cache\arxiv\            downloaded arXiv PDFs
arxiv\metadata.jsonl    harvested arXiv metadata
figures\  compute\      the compute server's figures and working folder
outputs\                files made by the documents server
```

## Security

`compute`'s `python` executes model-written code on your machine; there is no sandbox. Switch `compute` on only
when you need it.

## Development

```powershell
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\pytest
.venv\Scripts\ruff check; .venv\Scripts\ruff format --check
```

On Linux use `.venv/bin/` instead of `.venv\Scripts\`.

## Layout

```
src/local_ai/
  cli.py            the command line (local-ai)
  data.py           ZIM and arXiv downloads (local-ai data)
  servers/          MCP servers: library (+ zim, arxiv, importers), compute, documents;
                    common.py (settings, embeddings), bibtex.py
config/             mcp.json templates (Windows, Linux)
docs/               servers, offline data
tests/              pytest suite
```
