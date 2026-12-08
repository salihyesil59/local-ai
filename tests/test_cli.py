"""The command line (local-library search / read / wiki / docs / list) over a small library of its own."""

import subprocess
import sys

import pytest

from local_library import cli

PLANCK = "Planck's law describes black-body radiation. The spectral radiance depends on temperature and frequency."
NOETHER = "Noether's theorem: every continuous symmetry of the action has a conserved quantity."


@pytest.fixture
def library(tmp_path, monkeypatch):
    lib = tmp_path / "library"
    (lib / "physics").mkdir(parents=True)
    (lib / "physics" / "planck.md").write_text(PLANCK, encoding="utf-8")
    (lib / "noether.txt").write_text(NOETHER, encoding="utf-8")
    monkeypatch.setenv("LOCAL_LIBRARY_DIR", str(lib))
    monkeypatch.setenv("LOCAL_LIBRARY_ZIM_DIR", "")
    monkeypatch.setenv("LOCAL_LIBRARY_EMBED_BACKEND", "none")
    return lib


def run(capsys, *argv):
    code = cli.main(list(argv))
    return code, capsys.readouterr().out


def test_search_finds_a_passage_and_read_shows_it_whole(library, capsys):
    code, out = run(capsys, "search", "black-body", "radiation")
    assert code == 0
    assert "Planck's law" in out and "source: physics" in out
    chunk = out.split("[chunk ", 1)[1].split("]", 1)[0]
    code, out = run(capsys, "read", chunk)
    assert code == 0 and "spectral radiance" in out


def test_read_a_file_by_its_path_with_forward_slashes(library, capsys):
    code, out = run(capsys, "read", "physics/planck.md")
    assert code == 0 and "Planck's law" in out


def test_scope_limits_the_search_to_one_folder(library, capsys):
    _, out = run(capsys, "search", "theorem", "symmetry", "--scope", "physics")
    assert "Noether" not in out


def test_scope_takes_several_folders(library, capsys):
    (library / "math").mkdir()
    (library / "math" / "groups.md").write_text("A symmetry group acts on a set.", encoding="utf-8")
    _, out = run(capsys, "search", "symmetry", "radiation", "--scope", "physics,math")
    assert "source: physics/planck.md" in out and "source: math/groups.md" in out and "Noether" not in out


def test_reading_a_chunk_says_which_chunk_comes_next(library, capsys):
    paragraphs = [f"Paragraph {n} about entropy. " + "Filler words go here. " * 80 for n in range(1, 6)]
    (library / "physics" / "long.txt").write_text("\n\n".join(paragraphs), encoding="utf-8")
    _, out = run(capsys, "search", "entropy", "--scope", "physics", "-k", "20")
    first = min(int(c.split("]", 1)[0]) for c in out.split("[chunk ")[1:])
    _, out = run(capsys, "read", str(first))
    assert "Paragraph 1 " in out and "Paragraph 4 " not in out
    following = int(out.rsplit("[Read on: chunk ", 1)[1].split("]", 1)[0])
    _, out = run(capsys, "read", str(following))
    assert "Paragraph 4 " in out


def test_unknown_source_fails_with_a_hint(library, capsys):
    code, out = run(capsys, "read", "999999")
    assert code == 1 and out.startswith("Not found: 999999")


def test_no_match_says_what_to_try(library, capsys):
    _, out = run(capsys, "search", "zzzqqq")
    assert "No matches" in out


def test_list_names_the_library_folders_and_no_archives(library, capsys):
    code, out = run(capsys, "list")
    assert code == 0
    assert "physics" in out and "Offline Wikipedia: none" in out and "Offline docs (for --lib): none" in out


def test_the_index_lives_in_a_hidden_folder_of_the_library_that_is_not_indexed(library, capsys):
    run(capsys, "search", "black-body")
    assert (library / ".local-library" / "library.sqlite").is_file()
    (library / ".local-library" / "stray.md").write_text("Zzzqqq inside the data folder.", encoding="utf-8")
    _, out = run(capsys, "search", "zzzqqq")
    assert "No matches" in out
    _, out = run(capsys, "list")
    assert ".local-library" not in out


def test_docs_without_archives_says_so(library, capsys):
    _, out = run(capsys, "docs", "pathlib.Path.glob")
    assert "No offline documentation installed" in out


def test_the_command_line_does_not_load_mcp(library):
    """mcp takes most of a search's start-up time and only the MCP servers need it."""
    code = (
        "import sys; from local_library import cli; cli.main(['search', 'Planck']); "
        "sys.exit(1 if 'mcp' in sys.modules else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 0


def test_the_mcp_server_still_offers_both_tools(library):
    from local_library.servers.library.server import build_server

    server = build_server()
    names = {tool.name for tool in server._tool_manager.list_tools()}
    assert {"search_library", "read_library", "wikipedia", "docs"} <= names


def test_skills_install_fills_in_the_command_and_the_library(library, tmp_path, capsys):
    (library / "cooking").mkdir()
    code, out = run(capsys, "skills", "install", "--dir", str(tmp_path / "skills"))
    assert code == 0
    command = cli.local_library_command()
    for name in ("local-library", "web-search"):
        text = (tmp_path / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert text.startswith(f"---\nname: {name}\n") and f"L={command}\n" in text and "<local-library>" not in text
        # an unquoted YAML value must not hold ": ", or agents (pi) cannot read the description
        description = text.split("\n")[2].removeprefix("description: ")
        assert description and ": " not in description
    library_skill = (tmp_path / "skills" / "local-library" / "SKILL.md").read_text(encoding="utf-8")
    assert "(for `--scope`): cooking, physics." in library_skill and "(for `--lib`): see list." in library_skill


def test_skills_install_quotes_a_command_with_a_space(library, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "local_library_command", lambda: "C:/Users/First Last/local-library.exe")
    run(capsys, "skills", "install", "--dir", str(tmp_path / "skills"))
    text = (tmp_path / "skills" / "local-library" / "SKILL.md").read_text(encoding="utf-8")
    assert 'L="C:/Users/First Last/local-library.exe"\n' in text and '"$L" search ' in text and "\n$L " not in text
