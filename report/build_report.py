"""Build an accessible PDF from a Markdown report: Markdown -> HTML -> PDF with headless Chrome.

    uv run python report/build_report.py report/assignment11-report.md report/assignment11-report.pdf

Figures are written in Markdown as ![alt text](figures/name.svg "caption") and become a figure with a caption.
After printing, the PDF's title, language, and viewer preference are set and the structure is checked.
"""

from __future__ import annotations

import argparse
import html
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown
from pypdf import PdfReader, PdfWriter
from pypdf.generic import BooleanObject, NameObject, TextStringObject

HERE = Path(__file__).resolve().parent
BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


def browser() -> str:
    for path in BROWSERS:
        if Path(path).exists():
            return path
    raise SystemExit("no Chrome or Edge found")


def to_html(md_text: str, base_dir: Path, author: str) -> str:
    title_match = re.search(r"^# (.+)$", md_text, flags=re.M)
    title = title_match.group(1).strip() if title_match else "Report"
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists", "attr_list"])

    def figure(match: re.Match) -> str:
        alt, src, caption = match.group(1), match.group(2), match.group(3) or ""
        cap = f'<p class="caption">{caption}</p>' if caption else ""
        return f'<div class="figure"><img src="{html.escape(src)}" alt="{alt}">{cap}</div>'

    body = re.sub(r'<p><img alt="([^"]*)" src="([^"]+)"(?: title="([^"]*)")? ?/?></p>', figure, body)
    css = (HERE / "style.css").read_text(encoding="utf-8")
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
        f'<meta name="author" content="{html.escape(author)}"><style>{css}</style></head><body>{body}</body></html>'
    ), title


def print_pdf(html_path: Path, pdf_path: Path) -> None:
    subprocess.run(
        [browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--export-tagged-pdf",
         "--generate-pdf-document-outline", f"--print-to-pdf={pdf_path}", html_path.as_uri()],
        check=True, capture_output=True, timeout=180,
    )


def finish_pdf(pdf_path: Path, title: str, author: str, subject: str) -> None:
    writer = PdfWriter(clone_from=PdfReader(str(pdf_path)))
    writer.add_metadata({"/Title": title, "/Author": author, "/Subject": subject})
    root = writer._root_object
    root[NameObject("/Lang")] = TextStringObject("en-US")
    root[NameObject("/ViewerPreferences")] = writer._add_object(
        __import__("pypdf").generic.DictionaryObject({NameObject("/DisplayDocTitle"): BooleanObject(True)})
    )
    with open(pdf_path, "wb") as handle:
        writer.write(handle)


def structure_counts(pdf_path: Path) -> dict[str, int]:
    """Count the tag types in the PDF's structure tree."""
    reader = PdfReader(str(pdf_path))
    counts: dict[str, int] = {}
    alt_figures = 0
    root = reader.trailer["/Root"].get("/StructTreeRoot")
    stack = [root.get_object()] if root else []
    seen: set[int] = set()
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        tag = node.get("/S")
        if tag:
            counts[str(tag)] = counts.get(str(tag), 0) + 1
            if str(tag) == "/Figure" and node.get("/Alt"):
                alt_figures += 1
        kids = node.get("/K")
        if kids is None:
            continue
        kids = kids if isinstance(kids, list) else [kids]
        for kid in kids:
            kid = kid.get_object() if hasattr(kid, "get_object") else kid
            if hasattr(kid, "get") and not isinstance(kid, (int, str)):
                stack.append(kid)
    counts["Figure with Alt"] = alt_figures
    return counts


def check_pdf(pdf_path: Path) -> list[str]:
    """Return a list of accessibility problems found (empty means the checks passed)."""
    reader = PdfReader(str(pdf_path))
    root = reader.trailer["/Root"]
    problems = []
    if not root.get("/MarkInfo", {}).get("/Marked"):
        problems.append("the PDF is not marked as tagged (/MarkInfo /Marked)")
    if "/StructTreeRoot" not in root:
        problems.append("no structure tree (/StructTreeRoot)")
    if not root.get("/Lang"):
        problems.append("no document language (/Lang)")
    if not (reader.metadata and reader.metadata.title):
        problems.append("no document title in the metadata")
    if not root.get("/ViewerPreferences", {}).get("/DisplayDocTitle"):
        problems.append("the viewer is not told to show the title (/DisplayDocTitle)")
    empty_pages = [i + 1 for i, page in enumerate(reader.pages) if len((page.extract_text() or "").strip()) < 20]
    if empty_pages:
        problems.append(f"pages with no extractable text (images only?): {empty_pages}")
    counts = structure_counts(pdf_path)
    if not any(k in counts for k in ("/H1", "/H2")):
        problems.append("no heading tags in the structure tree")
    figures = counts.get("/Figure", 0)
    if figures and counts["Figure with Alt"] < figures:
        problems.append(f"{figures - counts['Figure with Alt']} of {figures} figures have no alt text")
    return problems


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--author", default="TaftT")
    parser.add_argument("--subject", default="CS6300 exerciseAI")
    args = parser.parse_args()

    source = args.source.resolve()
    leftovers = re.findall(r"TODO|PENDING|\[your [^\]]*\]|\{\{[^}]*\}\}", source.read_text(encoding="utf-8"))
    if leftovers:
        raise SystemExit(f"the report still has placeholders: {sorted(set(leftovers))}")
    document, title = to_html(source.read_text(encoding="utf-8"), source.parent, args.author)
    with tempfile.TemporaryDirectory(dir=source.parent) as tmp:  # same folder, so relative figure paths work
        html_path = Path(tmp) / "report.html"
        html_path.write_text(document, encoding="utf-8")
        # relative image paths in the Markdown are relative to the source folder, one level up from tmp
        html_path.write_text(document.replace('src="', f'src="{source.parent.as_uri()}/'), encoding="utf-8")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        print_pdf(html_path, args.output.resolve())
    finish_pdf(args.output, title, args.author, args.subject)
    pages = len(PdfReader(str(args.output)).pages)
    print(f"wrote {args.output} ({pages} pages)")
    print("structure tags:", dict(sorted(structure_counts(args.output).items())))
    problems = check_pdf(args.output)
    print("accessibility checks:", "all passed" if not problems else "")
    for problem in problems:
        print(" - PROBLEM:", problem)


if __name__ == "__main__":
    main()
