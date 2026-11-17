"""Render the Mermaid diagrams in docs/ARCHITECTURE.md to SVG files with headless Chrome.

Needs Chrome or Edge installed and internet access to load mermaid from a CDN (pinned version).
The SVGs are committed, so building the report needs neither. Labels are plain SVG text (no HTML)
and the output is serialized as XML, so the files open on their own and a PDF keeps real text.
"""

from __future__ import annotations

import html
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11.4.0/dist/mermaid.esm.min.mjs"
DIAGRAMS = [
    ("workflow", "Agent workflow: understand, then record feedback, refuse, or build constraints; plan with tools, validate, then respond or fail safely"),
    ("components", "Components and trust boundaries: user input and model output are untrusted; local data stays out of Git"),
    ("ingestion", "Ingestion pipeline: pinned download, one text per exercise, embeddings, local vector store"),
]
BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


def browser() -> str:
    for path in BROWSERS:
        if Path(path).exists():
            return path
    raise SystemExit("no Chrome or Edge found")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    source = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```mermaid\n(.*?)```", source, flags=re.S)
    if len(blocks) != len(DIAGRAMS):
        raise SystemExit(f"expected {len(DIAGRAMS)} diagrams, found {len(blocks)}")
    page = f"""<!doctype html><meta charset="utf-8"><body><script type="module">
import mermaid from "{MERMAID}";
mermaid.initialize({{startOnLoad: false, theme: "neutral", htmlLabels: false, flowchart: {{htmlLabels: false}}}});
const blocks = {json.dumps(blocks)};
for (let i = 0; i < blocks.length; i++) {{
  const box = document.createElement("textarea");
  box.id = "x" + i;
  try {{
    const {{svg}} = await mermaid.render("m" + i, blocks[i]);
    const holder = document.createElement("div");
    holder.innerHTML = svg;
    box.textContent = new XMLSerializer().serializeToString(holder.querySelector("svg"));
  }} catch (e) {{
    box.textContent = "ERROR " + String(e.message || e);
  }}
  document.body.appendChild(box);
}}
</script></body>"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "diagrams.html"
        path.write_text(page, encoding="utf-8")
        dom = subprocess.run(
            [browser(), "--headless=new", "--disable-gpu", "--virtual-time-budget=20000", "--dump-dom", path.as_uri()],
            capture_output=True, timeout=120,
        ).stdout.decode("utf-8", errors="replace")
    figures = ROOT / "report" / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    for index, (name, description) in enumerate(DIAGRAMS):
        match = re.search(rf'<textarea id="x{index}">(.*?)</textarea>', dom, flags=re.S)
        if not match:
            raise SystemExit(f"the {name} diagram was not rendered")
        svg = html.unescape(match.group(1))
        if svg.startswith("ERROR") or "Syntax error" in svg:
            raise SystemExit(f"Mermaid failed on the {name} diagram: {svg[:300]}")
        label = html.escape(description, quote=True)
        root = re.match(r"<svg\b[^>]*>", svg).group(0)
        new_root = re.sub(r'\s(role|aria-label)="[^"]*"', "", root)  # Mermaid sets its own role; replace it
        new_root = new_root.replace("<svg", f'<svg role="img" aria-label="{label}"', 1)
        svg = new_root + svg[len(root):]
        svg = re.sub(r"(<svg\b[^>]*>)", rf"\1<title>{html.escape(description)}</title>", svg, count=1)
        (figures / f"{name}.svg").write_text(svg, encoding="utf-8")
        print(f"wrote report/figures/{name}.svg ({len(svg):,} characters, {svg.count('<foreignObject')} foreignObject)")


if __name__ == "__main__":
    main()
