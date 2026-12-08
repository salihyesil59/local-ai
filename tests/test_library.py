from pathlib import Path

import pymupdf
import pytest
from libzim.writer import Creator, Hint, Item, StringProvider

from local_library.servers.common import HashEmbedder, connect, fts_all, fts_phrases
from local_library.servers.library.server import (
    FTS_TOKENIZER,
    PER_DOC,
    SCHEMA,
    Library,
    chunk_text,
    html_sections,
    strip_running_lines,
)


def make_pdf(path, pages):
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text)
    doc.save(path)


class Article(Item):
    def __init__(self, path, title, html):
        super().__init__()
        self.path_, self.title_, self.html = path, title, html

    def get_path(self):
        return self.path_

    def get_title(self):
        return self.title_

    def get_mimetype(self):
        return "text/html"

    def get_contentprovider(self):
        return StringProvider(self.html)

    def get_hints(self):
        return {Hint.FRONT_ARTICLE: True}


def make_zim(path):
    with Creator(str(path)).config_indexing(True, "eng") as creator:
        creator.set_mainpath("Speed_of_light")
        creator.add_item(
            Article(
                "Speed_of_light",
                "Speed of light",
                "<html><body><h1>Speed of light</h1><p>The speed of light in vacuum is 299792458 metres per second.</p>"
                "<h2>History</h2><p>Ole Roemer estimated it in 1676 from the moons of Jupiter.</p></body></html>",
            )
        )
        creator.add_item(
            Article("Banana", "Banana", "<html><body><p>A banana is an elongated, edible fruit.</p></body></html>")
        )
        for k, v in {
            "Title": "Test",
            "Language": "eng",
            "Creator": "t",
            "Publisher": "t",
            "Description": "test",
            "Name": "test",
            "Date": "2026-01-01",
        }.items():
            creator.add_metadata(k, v)


@pytest.fixture
def lib(tmp_path):
    papers = tmp_path / "papers"
    papers.mkdir()
    make_pdf(
        papers / "qm.pdf",
        ["Schrodinger equation describes wave functions.", "The hydrogen atom ground state energy is -13.6 eV."],
    )
    (papers / "notes.md").write_text("Black body radiation follows Planck's law.")
    zim = tmp_path / "wiki.zim"
    make_zim(zim)
    return Library(tmp_path / "lib.sqlite", zim_paths=[str(zim)], embedder=HashEmbedder()), papers


def test_chunking_overlaps_and_respects_size():
    text = ("Sentence number one is here. " * 200).strip()
    chunks = chunk_text(text, size=500, overlap=50)
    assert len(chunks) > 5 and all(len(c) <= 500 for c in chunks)


def test_strip_running_lines_keeps_content_and_first_heading():
    words = "alpha beta gamma delta epsilon zeta eta theta iota kappa".split()
    pages = [
        "\n".join(
            [f"Copyright Press 2021 v{n}.0", "Gauge Theory", "Exercises"]
            + [f"The {w} field meets the {words[n - 1]} field." for w in words[:4]]
            + [f"(3.{n})", str(n)]
        )
        for n in range(1, 11)
    ]
    out = strip_running_lines(pages)
    assert out[0].splitlines()[:2] == ["Copyright Press 2021 v1.0", "Gauge Theory"]  # first occurrence stays
    assert all("Copyright" not in p and "Gauge Theory" not in p for p in out[1:])
    # one-word lines, equation and page numbers and the body stay on every page
    assert all("Exercises" in p and f"(3.{n})" in p for n, p in enumerate(out, 1))
    assert out[9].splitlines()[-1] == "10" and "The delta field meets the kappa field." in out[9]
    # a line on fewer than three pages is not a running head
    assert strip_running_lines(["Same Title\nA", "Same Title\nB"]) == ["Same Title\nA", "Same Title\nB"]


def test_running_heads_are_left_out_of_index_and_read_and_scans_are_listed(tmp_path, monkeypatch):
    papers = tmp_path / "papers"
    papers.mkdir()
    words = "alpha beta gamma delta epsilon zeta".split()
    make_pdf(
        papers / "book.pdf", [f"Field Theory Notes\n\n{w} field on page {n}.\n\n{n}" for n, w in enumerate(words, 1)]
    )
    make_pdf(papers / "scan.pdf", ["", ""])
    monkeypatch.setenv("LOCAL_LIBRARY_DIR", str(papers))
    library = Library(tmp_path / "run.sqlite", zim_paths=[], embedder=HashEmbedder())
    library.index_folder(str(papers))

    texts = [r["text"] for r in library.conn.execute("SELECT text FROM chunks ORDER BY id")]
    assert sum("Field Theory Notes" in t for t in texts) == 1  # only on the first page
    page1, page3 = library.read_file("book.pdf", page=1, pages=1), library.read_file("book.pdf", page=3, pages=1)
    assert "Field Theory Notes" in page1
    assert "Field Theory Notes" not in page3 and "gamma field on page 3." in page3
    assert [Path(p).name for p in library.textless()] == ["scan.pdf"]
    assert library.textless(papers / "elsewhere") == []


def test_html_sections():
    sections = html_sections("<h1>T</h1><p>a</p><script>x()</script><h2>H</h2><p>b &amp; c</p>")
    assert sections == [("T", "a"), ("H", "b & c")]


def test_index_and_search_pdf(lib):
    library, papers = lib
    stats = library.index_folder(papers)
    assert stats["indexed"] == 2 and stats["chunks"] >= 3
    hits = library.search("hydrogen ground state energy", sources="pdf")
    assert hits[0]["locator"] == "page 2" and "13.6" in hits[0]["text"]
    # unchanged files are skipped, deleted files removed
    assert library.index_folder(papers)["unchanged"] == 2
    (papers / "notes.md").unlink()
    assert library.index_folder(papers)["removed"] == 1


def test_zim_retrieve_then_rank(lib):
    library, _ = lib
    hits = library.search("speed of light vacuum", sources="zim")
    assert hits and hits[0]["kind"] == "zim" and "299792458" in hits[0]["text"]
    # Turkish query, English terms supplied separately
    hits = library.search("ışık hızı", sources="zim", english_query="light speed Roemer")
    assert any("Roemer" in h["text"] for h in hits)


def test_read_chunk_with_neighbors(lib):
    library, papers = lib
    library.index_folder(papers)
    hit = library.search("Schrodinger wave functions", sources="pdf")[0]
    full = library.read_chunk(hit["id"], neighbors=1)
    assert "Schrodinger" in full["text"] and "13.6" in full["text"]


def test_a_chunk_id_with_a_page_reads_its_pdf_on_from_the_chunks_page(tmp_path):
    papers = tmp_path / "papers"
    papers.mkdir()
    make_pdf(
        papers / "book.pdf", ["Contents.", "Pauli matrices are Hermitian.", "Their eigenvalues are plus and minus one."]
    )
    library = Library(tmp_path / "pages.sqlite", zim_paths=[], embedder=HashEmbedder())
    library.index_folder(papers)
    hit = library.search("Pauli matrices Hermitian", sources="pdf")[0]
    assert hit["locator"] == "page 2"
    on = library.read_chunk_pages(hit["id"], page=2, pages=1)  # one page further than the chunk's
    assert "eigenvalues" in on and "Hermitian" not in on
    assert "Hermitian" in library.read_chunk_pages(hit["id"], page=1, pages=1)


def test_keyword_only_without_embeddings(tmp_path, lib):
    _, papers = lib
    no_embed = HashEmbedder()
    no_embed.available = False
    no_embed.embed = lambda texts, query=False: None
    library = Library(tmp_path / "kw.sqlite", zim_paths=[], embedder=no_embed)
    library.index_folder(papers)
    assert "13.6" in library.search("hydrogen", sources="pdf")[0]["text"]


def test_library_folder_is_indexed_on_search_and_readable(tmp_path, monkeypatch):
    from local_library.servers.library import server

    papers = tmp_path / "papers"
    (papers / "qm").mkdir(parents=True)
    make_pdf(papers / "qm" / "atoms.pdf", ["Intro page.", "The hydrogen atom ground state energy is -13.6 eV."])
    monkeypatch.setenv("LOCAL_LIBRARY_DIR", str(papers))
    library = Library(tmp_path / "auto.sqlite", zim_paths=[], embedder=HashEmbedder())

    hit = library.search("hydrogen ground state")[0]  # no index step: the library folder is picked up here
    assert "source: qm/atoms.pdf" in server.format_hit(hit)
    page2 = library.read_file(str(Path("qm") / "atoms.pdf"), page=2, pages=1)
    assert "(2 pages)" in page2 and "13.6" in page2 and "Intro" not in page2
    assert "Read on" not in page2  # the last page
    assert "[Read on: page=2 of 2]" in library.read_file("qm/atoms.pdf", page=1, pages=1)
    intro = library.search("intro page")[0]
    assert f"[Read on: chunk {intro['id']} page=2]" in library.read_chunk_pages(intro["id"], page=1, pages=1)
    with pytest.raises(FileNotFoundError):
        library.read_file(str(tmp_path / "auto.sqlite"))  # outside the library and not indexed

    (papers / "notes.md").write_text("Black body radiation follows Planck's law.", encoding="utf-8")
    library._auto_checked = 0  # skip the AUTO_INDEX_EVERY wait
    assert "Planck" in library.search("Planck black body")[0]["text"]


def test_auto_index_budget_spreads_a_large_first_index(lib):
    library, papers = lib
    stats = library.index_folder(papers, budget=0)
    assert stats["indexed"] == 1 and stats["pending"] == 1  # one file, then the budget is used up
    assert library.index_folder(papers, budget=0)["pending"] == 0


def test_read_arxiv_extracts_id_and_searches_query(tmp_path, monkeypatch):
    from local_library.servers.library import arxiv

    pdf_path = tmp_path / "2401.01234.pdf"
    make_pdf(
        pdf_path, ["Title and abstract", "Algorithm 1: Quantum phase estimation steps...", "Discussion and results."]
    )
    monkeypatch.setattr(arxiv, "cache_dir", lambda name: tmp_path)
    monkeypatch.setattr(arxiv, "http_get", lambda url, timeout=60: b"dummy")

    # Raw id
    res = arxiv.read_arxiv("2401.01234", page=1, pages=1)
    assert "Title and abstract" in res

    # URL format
    res_url = arxiv.read_arxiv("https://arxiv.org/abs/2401.01234", page=2, pages=1)
    assert "Quantum phase estimation" in res_url

    # In-paper query search
    res_query = arxiv.read_arxiv("2401.01234", query="estimation")
    assert "found 'estimation' on pages [2]" in res_query
    assert "Quantum phase estimation" in res_query


def test_read_pdf_reads_a_file_by_its_path(tmp_path, monkeypatch):
    from local_library.servers.library import arxiv

    paper = tmp_path / "somewhere" / "paper.pdf"
    paper.parent.mkdir()
    make_pdf(paper, ["Title and abstract", "Algorithm 1: Quantum phase estimation steps...", "Discussion."])
    first = arxiv.read_pdf(str(paper), page=1, pages=1)
    assert first.startswith("paper.pdf (3 pages)") and "Title and abstract" in first and "Algorithm 1" not in first
    assert "found 'algorithm' on pages [2]" in arxiv.read_pdf(f'"{paper}"', query="algorithm")  # a quoted path

    monkeypatch.setattr(arxiv, "library_dir", lambda: paper.parent)  # a relative path is a library file
    assert "Discussion." in arxiv.read_pdf("paper.pdf", page=3)
    assert arxiv.read_pdf(str(tmp_path / "nope.pdf")).startswith("Error: no PDF file")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    assert arxiv.read_pdf(str(tmp_path / "notes.txt")).startswith("Error: no PDF file")


def test_reading_returns_whole_pages_and_says_where_to_go_on(tmp_path):
    from local_library.servers.library import arxiv

    paper = tmp_path / "long.pdf"
    make_pdf(paper, [f"Page {n} starts. " + f"equation {n} " * 280 + f"Page {n} ends." for n in range(1, 9)])
    reply = arxiv.read_pdf(str(paper), page=1, pages=6)
    shown = [n for n in range(1, 9) if f"--- page {n} ---" in reply]
    assert shown[0] == 1 and 2 <= len(shown) < 6 and len(reply) <= 12000
    last = shown[-1]
    assert f"Page {last} ends." in reply and f"Page {last + 1} starts." not in reply  # no page is cut
    assert reply.endswith(f"Go on with page={last + 1}.]") and f"Pages {last + 1}," in reply
    rest = arxiv.read_pdf(str(paper), page=last + 1, pages=1)
    assert f"Page {last + 1} ends." in rest and "Go on with" not in rest


def test_a_search_with_a_scope_looks_only_into_that_folder(tmp_path, monkeypatch):
    papers = tmp_path / "papers"
    book = papers / "notebooks" / "cosmo"
    book.mkdir(parents=True)
    (papers / "general.md").write_text("The Hubble constant measures the expansion rate.", encoding="utf-8")
    (book / "friedmann.md").write_text("The Friedmann equation relates the Hubble rate to density.", encoding="utf-8")
    monkeypatch.setenv("LOCAL_LIBRARY_DIR", str(papers))
    library = Library(tmp_path / "scope.sqlite", zim_paths=[], embedder=HashEmbedder())

    assert {Path(h["path"]).name for h in library.search("Hubble")} == {"general.md", "friedmann.md"}
    assert [Path(h["path"]).name for h in library.search("Hubble", scope="notebooks/cosmo")] == ["friedmann.md"]
    (book / "planck.md").write_text("Planck measured the Hubble constant from the CMB.", encoding="utf-8")
    found = {Path(h["path"]).name for h in library.search("Hubble constant", scope="notebooks/cosmo")}
    assert found == {"friedmann.md", "planck.md"}  # a file added a moment ago is indexed by the scoped search
    assert len(library.search("Hubble constant", scope="cosmo")) == 2  # the name of a notebook is enough
    for bad in ("notebooks/none", "../outside"):
        with pytest.raises(ValueError):
            library.search("Hubble", scope=bad)


def keyword_library(tmp_path, files: dict[str, str]) -> Library:
    """A library of text files searched by keyword only (no embeddings)."""
    folder = tmp_path / "texts"
    folder.mkdir()
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    no_embed = HashEmbedder()
    no_embed.embed = lambda texts, query=False: None
    library = Library(tmp_path / "keyword.sqlite", zim_paths=[], embedder=no_embed)
    library.index_folder(folder)
    return library


def test_query_helpers_pair_and_join_the_topic_words():
    assert fts_phrases("the harmonic oscillator of a crystal") == '"harmonic oscillator"'
    assert fts_phrases("Bell inequality", "Bell inequality") == '"bell inequality"'
    assert fts_phrases("entropy") == ""
    assert fts_all("why is the speed of light constant") == '"speed" AND "light" AND "constant"'
    assert fts_all("entropy") == ""


def test_a_word_finds_its_other_forms(tmp_path):
    library = keyword_library(tmp_path, {"qm.txt": "The ladder operator raises the energy by one quantum."})
    assert library.search("operators", sources="library")
    assert library.search("raising", sources="library")


def test_words_side_by_side_rank_above_words_apart(tmp_path):
    apart = "Bell rang. " + "An inequality holds here. " * 3 + "Bell towers. " * 2
    library = keyword_library(
        tmp_path, {"apart.txt": apart, "together.txt": "Bell inequality: local hidden variables are ruled out."}
    )
    assert library.search("Bell inequality", sources="library")[0]["path"].endswith("together.txt")


def test_tables_of_contents_come_after_passages(tmp_path):
    contents = "\n".join(f"{n}.1 Entropy and temperature {n * 10}" for n in range(1, 12))
    library = keyword_library(
        tmp_path, {"contents.txt": contents, "text.txt": "Entropy is defined by the temperature of a system."}
    )
    hits = library.search("entropy temperature", sources="library")
    assert [h["path"].endswith("text.txt") for h in hits] == [True, False]


def test_one_file_does_not_fill_all_hits(tmp_path):
    big = "\n\n".join(
        f"Part {n}: the geodesic equation. " + "Geodesic. " * 5 + "Filler words. " * 120 for n in range(6)
    )
    other = "A long note with many other words. " * 40 + "It mentions a geodesic once."
    library = keyword_library(tmp_path, {"big.txt": big, "other.txt": other})
    hits = library.search("geodesic equation", sources="library", k=5)
    assert [Path(h["path"]).name for h in hits] == ["big.txt"] * PER_DOC + ["other.txt"] + ["big.txt"]


def test_an_older_keyword_index_is_rebuilt_with_stemming(tmp_path):
    db = tmp_path / "old.sqlite"
    old = connect(db)
    old.executescript(SCHEMA.replace(FTS_TOKENIZER, "unicode61 remove_diacritics 2"))
    old.execute("INSERT INTO docs (id, path, kind, title) VALUES (1, 'x.txt', 'text', 'x')")
    old.execute("INSERT INTO chunks (id, doc_id, ord, text) VALUES (7, 1, 0, 'The ladder operator raises n.')")
    old.execute("INSERT INTO chunks_fts (rowid, text) VALUES (7, 'The ladder operator raises n.')")
    old.commit()
    old.close()
    no_embed = HashEmbedder()
    no_embed.embed = lambda texts, query=False: None
    library = Library(db, zim_paths=[], embedder=no_embed)
    assert [h["id"] for h in library.search("operators", sources="text")] == [7]
