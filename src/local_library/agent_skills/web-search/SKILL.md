---
name: web-search
description: Search the web and read web pages. Use when the task needs information that is not in the project or may be newer than your training data, such as library docs, error messages, release notes, API changes or package versions.
---

# Web search

Two commands, run with the bash tool.

```bash
L=<local-library>
$L web search "your query" -n 8                     # DuckDuckGo, no API key: title, URL and snippet per result
$L web fetch "https://example.com/page"             # a page as plain text (first 12,000 characters)
$L web fetch "https://docs.python.org/3/whatsnew/3.15.html" --find "PEP 798"
```

`--find` prints only the lines around the text you look for on a long page (if the text is not on the page, the
page's headings are listed instead). A long reply ends with `[cut: continue with ... --offset N]`; run that to read
on. `--max-chars` changes how much is printed at once. Do not pipe the output through `grep` or `head`: use
`--find`, and the last line says how to go on.

## How to use it

1. Search with a short, specific query: the library or tool name plus the exact error text or feature.
2. Pick the one or two best results (official docs, the project's GitHub, its changelog) and fetch them. Snippets
   alone are often outdated or wrong.
3. Answer from what you read, and give the URLs you used.

- Do not fetch more pages than you need: each page fills your context.
- If search says DuckDuckGo refused, wait a little and retry once, or fetch a known URL directly
  (for example `https://pypi.org/project/<name>/` or `https://github.com/<owner>/<repo>`).
- Never put secrets, keys, private code or personal data in a search query or a URL.
- For textbooks, Wikipedia and programming docs that are in the offline library, use the local-library skill first.
