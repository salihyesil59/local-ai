---
name: local-library
description: Search and read the user's offline library - their books, papers and notes, offline Wikipedia and programming docs. Use before answering from memory on these subjects, and for exact API details.
---

# Offline library

Run with the bash tool. Everything is local (only `wiki` falls back to the online Wikipedia when the offline archive
has no match).

Library folders (for `--scope`): <library-folders>.
Offline programming docs (for `--lib`): <docs>.

```bash
L=<local-library>
$L list                                              # library folders, Wikipedia archives, docs (--lib names)
$L search "quantum harmonic oscillator ladder operators"
$L search "Schrödinger denklemi" --en "Schrodinger equation"
$L search "renormalization" --scope quantum-field-theory   # library folders from list
$L search "Noether theorem" --sources library,zim    # also offline Wikipedia and docs (slower)
$L read 1234                                         # a chunk id from a search hit, with the text around it
$L read 1234 --page 2                                # that hit's PDF, one page after the hit's page
$L wiki "Navier-Stokes equations" --section "Incompressible flow"
$L wiki "Türev" --lang tr                            # any Wikipedia language code: en, tr, de, fr, ...
$L docs "pandas.DataFrame.merge"
$L docs "pathlib.Path.glob" --lib python
```

## How to use it

- Programming APIs: `docs` with the full name (`numpy.linalg.solve`, `torch.nn.Linear`). For libraries without
  offline docs run `python -c "import scipy.integrate as m; help(m.solve_ivp)"` instead.
- Other subjects: `search` the library first (the user's own books are better than Wikipedia). When the question
  is not in the language of the books, pass key terms in that language with `--en`. `--scope` takes folder names
  from `list`, comma separated.
- A search hit starts with `[chunk N]`, the book and the page. `read N` shows it with the text around it.
- To read on, run what the last line says: `[Read on: chunk M]` → `read M`, `[Read on: chunk N page=3]` →
  `read N --page 3`. Do not read the next chunk ids one by one: they overlap.
- Do not pipe the output through `head`: it is already cut to a useful size, and the last line says how to go on.
- Long `wiki` and `docs` pages end with their section list: ask for one with `--section`.
- Cite what you used: book title and page, or the article name.
