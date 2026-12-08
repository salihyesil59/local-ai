"""local-library web: DuckDuckGo results and page text, without the internet (http_get is replaced)."""

from local_library import cli, web

RESULTS = """
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.python.org%2F3%2F&amp;rut=x">Python <b>docs</b></a>
<a class="result__snippet" href="x">The official <b>Python</b> documentation.</a>
<a rel="nofollow" class="result__a" href="https://duckduckgo.com/y.js?ad=1">An ad</a>
<a class="result__snippet" href="x">Buy now</a>
<a rel="nofollow" class="result__a" href="https://pypi.org/">PyPI</a>
<a class="result__snippet" href="x">Package index</a>
"""

PAGE = """<!doctype html><html><head><title>What's new</title><script>var x = 1;</script></head>
<body><nav><a>Home</a><a>About</a></nav>
<main><h1>What's new in 3.15</h1><p>Intro text.</p><h2>PEP 798</h2><p>Unpacking in comprehensions.</p>
<ul><li>first</li><li></li></ul></main><footer>Copyright</footer></body></html>"""


def test_results_unwrap_links_and_skip_ads():
    out = web.format_results(RESULTS, 8)
    assert out.startswith("1. Python docs\n   https://docs.python.org/3/\n   The official Python documentation.")
    assert "2. PyPI\n   https://pypi.org/" in out and "An ad" not in out


def test_page_text_keeps_the_main_content():
    title, text = web.page_text(PAGE, "text/html")
    assert title == "What's new"
    assert text.startswith("## What's new in 3.15") and "Unpacking in comprehensions." in text
    assert "Home" not in text and "Copyright" not in text and "var x" not in text


def test_fetch_finds_cuts_and_lists_headings(monkeypatch, capsys):
    monkeypatch.setattr(web, "http_get", lambda url, data=None: (PAGE, "text/html", url))
    assert cli.main(["web", "fetch", "example.com/new", "--find", "pep 798"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("URL: https://example.com/new\nTitle: What's new") and "Unpacking" in out
    assert cli.main(["web", "fetch", "https://example.com/new", "--max-chars", "10"]) == 0
    assert "[cut: continue with --offset 10]" in capsys.readouterr().out
    cli.main(["web", "fetch", "https://example.com/new", "--find", "walrus"])
    assert (
        "'walrus' is not on this page" in (out := capsys.readouterr().out)
        and "Headings: What's new in 3.15; PEP 798" in out
    )


def test_a_refused_search_is_one_line_and_exit_code_1(monkeypatch, capsys):
    monkeypatch.setattr(web, "http_get", lambda url, data=None: ("<p>anomaly detected</p>", "text/html", url))
    assert cli.main(["web", "search", "python"]) == 1
    assert capsys.readouterr().out.startswith("search refused by DuckDuckGo")
