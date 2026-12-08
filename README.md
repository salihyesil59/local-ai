# local-library

An offline library for local AI models and coding agents. It searches your own books, papers and notes on any
subject (PDF, .md, .txt), offline Wikipedia and offline programming documentation, without internet, and it can
search the web when you need something newer. Use it from the command line, as skills of a coding agent such as
[pi](https://github.com/badlogic/pi-mono) or Claude Code (`local-library skills install`), or as MCP tool servers in any
MCP client.

## Command line

```powershell
local-library list                                          # what is available offline
local-library search "quantum harmonic oscillator ladder operators"
local-library search "Schrödinger denklemi" --en "Schrodinger equation"
local-library search "Noether theorem" --sources library,zim   # also offline Wikipedia and docs (slower)
local-library search "renormalization" --scope quantum-field-theory   # folder names from list
local-library read 1234                                     # a chunk id from a search hit, with the text around it
local-library read 1234 --page 2                            # that hit's PDF, one page after the hit's page
local-library read "quantum-mechanics/Quantum Mechanics - David Tong.pdf" --page 120 --pages 2
local-library wiki "Navier-Stokes equations" --section "Incompressible flow"
local-library wiki "Türev" --lang tr                       # any Wikipedia language code
local-library docs "pathlib.Path.glob" --lib python
local-library index                                         # index the library now (--help for Zotero, BibTeX, arXiv)
local-library data status                                   # download / update ZIM archives and arXiv data (online)
local-library data update --check                           # what has newer releases; without --check, download them
local-library web search "python 3.15 release notes"        # search the web (online, DuckDuckGo, no API key)
local-library web fetch https://docs.python.org/3.15/whatsnew/3.15.html --find "PEP 798"
local-library skills install                                # install the agent skills (see below)
```

- `search` hits show a chunk id, the title, the page and `source:`. Read on with `read <chunk id>`, or read pages
  of the file with `read <source> --page P`. A reply that does not reach the end of the file says what to read
  next: `[Read on: chunk M]` or `[Read on: chunk N page=3]`.
- The library can hold any subject: its folders (as `list` shows them) are your own topics, and `--scope` takes
  one or more of them, separated by commas.
- `search` looks in the library by default; `--sources` adds `zim` (offline Wikipedia and docs) and `arxiv`
  (offline arXiv abstracts, after `local-library data arxiv harvest` and `local-library index --arxiv`).
- With a question in another language than your books, pass key terms in the books' language with `--en`.
- `wiki` uses the offline archive first and the online Wikipedia when it has no match (`--online` skips the
  archive) and `web` reads the internet. Everything else works without internet.
- The command line searches by keyword (`LOCAL_LIBRARY_EMBED_BACKEND=none`) unless you set another backend: an
  embedding model next to a large chat model costs memory and speed.
- Keyword search works in any language; it knows English word forms (`operators` also finds `operator`) and ranks passages that use the
  words together (`"Bell inequality"`) and that contain all of them first. Tables of contents and index pages come
  last, and one book has at most three hits in a row, so the hits come from several books.
- Running heads and footers of PDFs (a book's title or a copyright line on every page) are left out of the index
  and of the pages `read` shows, so they do not match every search for their words. An index from an older
  version keeps them until `local-library index --force` (about two minutes for 664 files; embeddings are made again
  if a backend is set).
- `local-library index` lists the PDFs that have no text: scans, which need OCR (e.g. `ocrmypdf`) before they can be
  searched.
- A search takes about 0.4 s once the files are in the OS cache (measured on Windows 11 with 664 files
  and 23 ZIM archives); the first one after a restart takes a few seconds. After an update from a version without
  word forms, the first search rebuilds the keyword index once (about 10 s for 45,000 passages).
- Output is plain text with `\n` line ends, also on Windows, and paths are written with `/`, so an agent can pass
  them to bash as they are.

### Skills for coding agents

A skill is a folder with a `SKILL.md` that tells the agent when and how to run a command. local-library comes with two:

- `local-library`: search and read your library, offline Wikipedia and offline docs (`search`, `read`, `wiki`,
  `docs`, `list`);
- `web-search`: search the web and read pages (`local-library web search`, `local-library web fetch`).

Install them for [pi](https://github.com/badlogic/pi-mono) or Claude Code:

```powershell
local-library skills install                 # into ~/.pi/agent/skills
local-library skills install --agent claude  # into ~/.claude/skills
local-library skills install --dir <folder>  # any other skill folder
```

The installed `SKILL.md` files call this installation's `local-library` by its full path, and the `local-library` skill
names the folders of your library and the offline docs, so the agent knows which questions it can answer from them
and what `--scope` and `--lib` take. Run `local-library skills install` again after adding folders or docs, and after an update of
local-library; it replaces the earlier copies. The skill texts are in
[src/local_library/agent_skills/](src/local_library/agent_skills/).

## MCP servers

| Command | Server | Tools | For |
|---|---|---|---|
| `local-library-mcp` | `library` | `search_library`, `read_library`, `wikipedia`, `docs`, `search_arxiv`, `read_arxiv`, `read_pdf` | Your library, offline Wikipedia & docs, arXiv |
| `local-library-compute` | `compute` | `python` (persistent kernel), `check_units`, `solve`, `reset`, `export_notebook` | Calculations you can verify |
| `local-library-documents` | `documents` | `make_pdf`, `make_docx` | An answer as a PDF or Word file |

[config/mcp.json.example](config/mcp.json.example) (Linux:
[config/mcp.linux.json.example](config/mcp.linux.json.example)) lists them for an MCP client; change the paths if
your folders differ. Details: [docs/servers.md](docs/servers.md).

## Setup (Windows)

Requirements: Python 3.10+ (3.13 recommended). All commands are for PowerShell.

```powershell
cd $HOME\Github\ai
git clone https://github.com/salihyesil59/local-library
cd local-library
py -3.13 -m venv .venv
.venv\Scripts\pip install -e ".[all]"
```

Use `".[dev]"` to also install the test and lint tools. Commands are installed in `.venv\Scripts\`
(`local-library.exe`, `local-library-mcp.exe`, …). Either call them with the full path or activate the environment
first with `.venv\Scripts\Activate.ps1`. If PowerShell blocks scripts, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

1. **Offline data:** put Kiwix ZIM archives (Wikipedia, DevDocs) into `LOCAL_LIBRARY_ZIM_DIR` (e.g.
   `C:\Users\you\wiki-zim`) and your PDFs into `LOCAL_LIBRARY_DIR` (e.g. `C:\Users\you\local-library`), or
   download them with `local-library data`. See [docs/offline-data.md](docs/offline-data.md).
2. **Index** (optional): `local-library index` indexes the library at once (~20 s for 560 files). Without it, searches
   index new and changed files as they go.
3. **Semantic ranking** (optional): needs an embedding model such as **Qwen3-Embedding-0.6B** on an
   OpenAI-compatible server (`LOCAL_LIBRARY_BASE_URL`, `LOCAL_LIBRARY_EMBED_MODEL`). Keyword search needs nothing else.

<details>
<summary><b>Setup on Linux</b></summary>

```bash
git clone https://github.com/salihyesil59/local-library ~/code/local-library && cd ~/code/local-library
python3 -m venv .venv
.venv/bin/pip install -e ".[all]"
```

Commands are in `.venv/bin/` (no `.exe`). In path lists (`LOCAL_LIBRARY_ZIM_DIR`) use `:` instead of `;`. Everything
else is the same as on Windows.

</details>

## Configuration

The command line and the servers read the same environment variables (set them in your environment, or in
`mcp.json` → `env` for the servers). `%USERPROFILE%` is `C:\Users\<you>` on Windows; on Linux the defaults are
under `~`.

| Variable | Default | Used for |
|---|---|---|
| `LOCAL_LIBRARY_DIR` | `%USERPROFILE%\local-library` | your PDF / .md / .txt files, indexed automatically |
| `LOCAL_LIBRARY_ZIM_DIR` | `%USERPROFILE%\wiki-zim` | ZIM folders and/or files, separated by `;` (Linux: `:`) |
| `LOCAL_LIBRARY_EMBED_BACKEND` | `server` (`none` on the command line) | `none` for keyword search only, `hash` in tests |
| `LOCAL_LIBRARY_BASE_URL` | `http://localhost:8888/v1` | OpenAI-compatible server for embeddings |
| `LOCAL_LIBRARY_API_KEY` | `local` | API key sent to that server |
| `LOCAL_LIBRARY_EMBED_MODEL` | `default` | embedding model id on that server |
| `LOCAL_LIBRARY_EMBED_BASE_URL` | `LOCAL_LIBRARY_BASE_URL` | server of the embedding model, when it is another one |
| `LOCAL_LIBRARY_EMBED_QUERY_TASK` | retrieval instruction for Qwen3-Embedding | instruction put before queries; empty turns it off |
| `LOCAL_LIBRARY_RERANK_MODEL` | | optional cross-encoder for `library` (extra `[rerank]`) |

The library is one folder of your own: its subfolders are your topics (the examples above use a physics
library; name the folders after your own subjects). What local-library keeps for it is in its hidden folder
`.local-library`, which is never indexed itself; deleting it only costs a re-index:

```
library.sqlite          search index: chunks, BM25 (FTS5, English word stems) index, (optional) embedding vectors
cache\arxiv\            downloaded arXiv PDFs
arxiv\metadata.jsonl    harvested arXiv metadata
```

The `compute` and `documents` servers write their files (figures, notebooks, PDFs, Word files) into the folder
they run in, that is the project folder of the agent that started them.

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
src/local_library/
  cli.py            the command line (local-library), skills install
  web.py            web search and page reading (local-library web)
  agent_skills/     the SKILL.md files that local-library skills install writes
  data.py           ZIM and arXiv downloads (local-library data)
  servers/          MCP servers: library (+ zim, arxiv, importers), compute, documents;
                    common.py (settings, embeddings), bibtex.py
config/             mcp.json templates (Windows, Linux)
docs/               servers, offline data
tests/              pytest suite
```
