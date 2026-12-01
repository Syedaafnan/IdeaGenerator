"""Build the PDFs for submission with headless Chrome.

    python -m pip install markdown==3.7
    python docs/report/make_pdf.py

Writes docs/report/report.html and screenshots.html, then prints both to PDF with Chrome
(set CHROME to the browser path if it is not in the default place).
"""

from __future__ import annotations

import os
import pathlib
import re
import subprocess

import markdown

HERE = pathlib.Path(__file__).resolve().parent
SHOTS = HERE.parent / "screenshots"
CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
CSS = """
@page { size: A4; margin: 16mm 15mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 9.6pt; line-height: 1.38; color: #111; }
h1 { font-size: 17pt; margin: 0 0 4pt; }
h2 { font-size: 12.5pt; margin: 12pt 0 4pt; border-bottom: 1px solid #bbb; padding-bottom: 2pt; }
h3 { font-size: 10.5pt; margin: 9pt 0 3pt; }
p, li { margin: 3pt 0; }
table { border-collapse: collapse; width: 100%; margin: 5pt 0; font-size: 8.4pt; page-break-inside: avoid; }
th, td { border: 1px solid #bbb; padding: 2.5pt 4pt; vertical-align: top; text-align: left; }
th { background: #eee; }
code { font-family: Consolas, monospace; font-size: 8.6pt; background: #f3f3f3; padding: 0 2px; }
pre { background: #f3f3f3; padding: 5pt; font-size: 8pt; white-space: pre-wrap; page-break-inside: avoid; }
img { max-width: 100%; display: block; margin: 6pt auto; }
figure { margin: 0 0 10pt; page-break-inside: avoid; }
figcaption { font-size: 9pt; margin-top: 3pt; }
"""


def page(title: str, body: str) -> str:
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{title}</title>"
        f"<style>{CSS}</style></head><body>{body}</body></html>"
    )


def report_html() -> pathlib.Path:
    md = (HERE / "report.md").read_text(encoding="utf-8")
    body = markdown.markdown(md, extensions=["tables", "fenced_code", "sane_lists"])
    out = HERE / "report.html"
    out.write_text(page("Project report", body), encoding="utf-8")
    return out


def screenshots_html() -> pathlib.Path:
    rows = []
    for line in (SHOTS / "README.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 6 and re.fullmatch(r"\d\d", cells[0]):
            rows.append((cells[0], [f.strip() for f in cells[1].split(",")], cells[3]))
    parts = ["<h1>Screenshots</h1><p>Idea Generator with Go / No-Go, CS4032. One line caption per screenshot.</p>"]
    for num, files, caption in rows:
        imgs = "".join(f"<img src='../screenshots/{f}'>" for f in files if (SHOTS / f).exists())
        parts.append(f"<figure>{imgs}<figcaption><b>{int(num)}.</b> {caption}</figcaption></figure>")
    out = HERE / "screenshots.html"
    out.write_text(page("Screenshots", "".join(parts)), encoding="utf-8")
    return out


def to_pdf(html: pathlib.Path) -> None:
    pdf = html.with_suffix(".pdf")
    subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={pdf}", html.as_uri()],
        check=True, capture_output=True,
    )
    html.unlink()
    print("wrote", pdf)


if __name__ == "__main__":
    to_pdf(report_html())
    to_pdf(screenshots_html())
