"""Documents MCP server: the model writes Markdown (formulas in LaTeX, tables, code) and gets a PDF or Word file the
user can open, in any MCP client ("give it to me as a PDF").

Tools: make_pdf(markdown, title, filename), make_docx(markdown, title, filename)
Files go to the folder the server runs in (the agent's working folder).
Needs pandoc (https://pandoc.org; on Windows: winget install JohnMacFarlane.Pandoc), and for PDF a LaTeX engine
(xelatex, lualatex, pdflatex or tectonic).

Run:  local-library-documents   (or: python -m local_library.servers.documents.server)
"""

from __future__ import annotations

import datetime
import json
import shutil
import subprocess
from pathlib import Path

from local_library.servers.common import FastMCP, slugify

mcp = FastMCP("documents")


class ExportError(RuntimeError):
    pass


def pdf_engine() -> str | None:
    for engine in ("xelatex", "lualatex", "pdflatex", "tectonic"):
        if shutil.which(engine):
            return engine
    return None


def run_pandoc(src: Path, out: Path, fmt: str) -> None:
    """Run pandoc on a Markdown file; ExportError (with what to install) when it cannot."""
    pandoc = shutil.which("pandoc")
    if not pandoc:
        raise ExportError(
            "pandoc is not installed (https://pandoc.org; on Windows: winget install JohnMacFarlane.Pandoc)."
        )
    cmd = [pandoc, str(src), "-o", str(out), "--resource-path", str(src.parent)]
    if fmt == "pdf":
        engine = pdf_engine()
        if not engine:
            raise ExportError(
                "PDF needs a LaTeX engine (xelatex, lualatex, pdflatex or tectonic): install TeX Live or tectonic."
            )
        cmd += ["--pdf-engine", engine]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        raise ExportError(f"pandoc failed: {result.stderr.strip()[-2000:]}")


def outputs_dir() -> Path:
    """The working folder of the server: the agent starts it in the project it works on."""
    return Path.cwd()


def make(markdown: str, title: str, filename: str, fmt: str) -> str:
    """Write the document and return the line the user reads: "Saved PDF: <path>"."""
    if not markdown.strip():
        raise ValueError("Give the content of the document as Markdown.")
    folder = outputs_dir()
    base = slugify(filename or title or "document")
    out, n = folder / f"{base}.{fmt}", 2
    while out.exists():  # an earlier document keeps its name
        out, n = folder / f"{base}-{n}.{fmt}", n + 1
    src = out.with_suffix(".md")
    front = [f"title: {json.dumps(title, ensure_ascii=False)}"] if title.strip() else []
    front.append(f"date: {datetime.date.today().isoformat()}")
    src.write_text("---\n" + "\n".join(front) + "\n---\n\n" + markdown.strip() + "\n", encoding="utf-8")
    run_pandoc(src, out, fmt)
    return f"Saved {fmt.upper()}: {out}"


@mcp.tool()
def make_pdf(markdown: str, title: str = "", filename: str = "", also_docx: bool = False) -> str:
    """Make a PDF file of a text for the user to download. Use it when the user asks for a PDF.

    markdown: the whole content in Markdown: headings (#, ##), lists, tables, code blocks, formulas in LaTeX
              ($...$ inline, $$...$$ on their own line). Write the full text here, not a summary of it.
    title: shown at the top of the document. filename: a short name for the file (without extension).
    also_docx: true when the user wants the same document as a Word (.docx) file too.
    Returns "Saved PDF: <path>" (and "Saved DOCX: <path>"); tell the user where the file is.
    """
    saved = [make(markdown, title, filename, "pdf")]
    if also_docx:
        saved.append(make(markdown, title, filename, "docx"))
    return "\n".join(saved)


@mcp.tool()
def make_docx(markdown: str, title: str = "", filename: str = "") -> str:
    """Make a Word (.docx) file of a text for the user to download. Use it when the user asks for a Word file.

    markdown: the whole content in Markdown (headings, lists, tables, code, LaTeX formulas become Word equations).
    title: shown at the top. filename: a short name for the file (without extension).
    Returns "Saved DOCX: <path>"; tell the user where the file is.
    """
    return make(markdown, title, filename, "docx")


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
