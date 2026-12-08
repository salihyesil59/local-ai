# Offline data

## Kiwix ZIM archives

Kiwix publishes Wikipedia (whole, or topic archives such as physics, medicine, history or chemistry, in many
languages) and the DevDocs documentation as single files, updated monthly. The archives below are examples.
`nopic` archives keep the full text and the formulas (as TeX) without images. Put them into `LOCAL_LIBRARY_ZIM_DIR`
(default `%USERPROFILE%\wiki-zim`, on Linux `~/wiki-zim`) and restart the MCP client so the servers
reload. The command line (`local-library docs`, `local-library wiki`) sees them at once.

| Archive | Size |
|---|---|
| `wikipedia_en_physics_nopic_2026-07.zim` | 318 MB |
| `wikipedia_en_mathematics_nopic_2026-09.zim` | 366 MB |
| `wikipedia_en_astronomy_nopic_2026-08.zim` | 404 MB (cosmology, astrophysics) |
| `wikipedia_tr_physics_nopic_2026-07.zim` / `wikipedia_tr_mathematics_nopic_2026-07.zim` | 64 MB / 33 MB |
| `devdocs_en_<library>_<date>.zim`: python, numpy, pandas, matplotlib, pytorch, scikit-learn, scikit-image, statsmodels, sqlite, git, bash, latex, markdown, requests, c, cpp, cmake | a few MB each |

How the servers use them:

- `wikipedia` reads the `wikipedia_*` files (language from the ZIM metadata or the file name), `docs` the `devdocs_*` files.
- `search_library` with `sources=zim` searches passages in all archives.
- On the command line: `local-library wiki`, `local-library docs` and `local-library search --sources zim`; `local-library list` shows
  which archives were found.

Browse newer releases at [download.kiwix.org/zim/wikipedia](https://download.kiwix.org/zim/wikipedia/) and
[download.kiwix.org/zim/devdocs](https://download.kiwix.org/zim/devdocs/), or use the data commands below.

## Your library

Put books, lecture notes and papers on any subject (PDF / .md / .txt, subfolders included) into `LOCAL_LIBRARY_DIR`
(one subfolder per topic lets `--scope` pick topics; default
`%USERPROFILE%\local-library`, on Linux `~/local-library`). The topics are yours to choose; nothing in local-library
depends on a subject. As an example, free sources that work well for a physics and programming library:

- David Tong's Cambridge lecture notes ([davidtong.org/teaching](https://davidtong.org/teaching/));
- Sean Carroll's *Lecture Notes on General Relativity* (arXiv:gr-qc/9712019);
- *Scientific Python Lectures* and the SymPy manual (PDF);
- the Python documentation as plain text, since Python no longer publishes PDF docs.

## Data commands (online)

The data commands run in your shell, not in an MCP server, so they read `LOCAL_LIBRARY_ZIM_DIR` from the shell. PowerShell,
with the environment activated:

```powershell
$env:LOCAL_LIBRARY_ZIM_DIR = "$HOME\wiki-zim"         # permanently: setx LOCAL_LIBRARY_ZIM_DIR "$HOME\wiki-zim"
local-library data zim search physics --lang eng      # Kiwix catalog
local-library data zim download wikipedia_en_physics_nopic_2026-07.zim
local-library data zim update                         # newer releases replace old ones (--keep-old to keep)
local-library data arxiv harvest --set physics        # your subject's OAI set (cs, math, ...); incremental, the
                                                 # first run of a big set takes hours
local-library data arxiv pdfs 2401.00001 hep-th/9901001 --dest $HOME\papers\arxiv
local-library data status
local-library data update --check                     # what would be downloaded, without downloading
local-library data update                             # all of the above that has newer releases
```

On Linux: `export LOCAL_LIBRARY_ZIM_DIR=~/wiki-zim` and `--dest ~/papers/arxiv`.

ZIM downloads go to the first folder in `LOCAL_LIBRARY_ZIM_DIR` unless `--dest` is given. They resume after
interruptions and are checked against Kiwix's SHA-256 files.

`data update` updates everything that has newer releases in one run:

- each ZIM archive is replaced by its newest release in the Kiwix catalog (`--keep-old` keeps the old file);
- an archive that another downloader (aria2) left unfinished, with a `.aria2` file next to it, is downloaded
  again, and an interrupted download of ours (`.zim.part`) is resumed;
- every arXiv set harvested before is harvested again from its last date, and new abstracts are indexed.

A failure in one archive is reported with `failed:` and the others go on; the command then exits with code 1.
On Windows an archive an MCP server has open cannot be deleted: the new release is kept and the old file is
named, to be deleted after closing the client. The library's own files need no download; the index catches up
with them before each search. To run the update every month, a scheduled task will do, for example:

```powershell
schtasks /Create /SC MONTHLY /D 1 /ST 10:00 /TN "local-library update" /TR "$((Get-Command local-library).Source) data update"
```

The arXiv harvester follows arXiv's rules for bulk access: one request every few seconds, and it honours
Retry-After. Afterwards, run `local-library index` on the new PDFs and metadata for the `library` server.
