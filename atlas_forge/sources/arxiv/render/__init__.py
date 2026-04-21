from __future__ import annotations

from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from ..assets import extract_base_href, localize_image_assets
from .blocks import render_block
from .common import cleanup_markdown_output, squash_blank_lines
from .context import RenderContext
from .document import render_article
from .inline import render_inline_contents
from .links import (
    build_canonical_id_map,
    build_panel_children_map,
    build_panel_reference_map,
    build_semantic_anchor_map,
)


def convert_arxiv_html_to_raw_markdown(
    html: str,
    *,
    source_reference_catalog: Any = None,
    source_evidence: Any = None,
    strict_panel_reference_rewrite: bool = False,
    object_needs: Any = None,
) -> str:
    soup = BeautifulSoup(html, "html.parser")
    article = soup.select_one("article.ltx_document")
    if article is None:
        raise ValueError("Could not find arXiv HTML article body")

    context = RenderContext(
        citation_key_links=_build_citation_key_links(source_reference_catalog),
        canonical_ids=build_canonical_id_map(article),
        panel_reference_map=build_panel_reference_map(article),
        panel_children=build_panel_children_map(article),
        semantic_anchor_map=build_semantic_anchor_map(article),
        source_evidence=source_evidence,
        strict_panel_reference_rewrite=strict_panel_reference_rewrite,
        strict_panel_parent_ids=set(getattr(object_needs, "panel_parent_ids", [])),
        object_needs=object_needs,
    )
    lines = render_article(article, context, render_block=render_block, render_inline_contents=render_inline_contents)
    return cleanup_markdown_output(squash_blank_lines(lines))


def write_raw_markdown_from_arxiv_html(html_path: Path, output_path: Path) -> Path:
    html = html_path.read_text(encoding="utf-8")
    markdown = convert_arxiv_html_to_raw_markdown(html)
    base_href = extract_base_href(html)
    markdown = localize_image_assets(markdown, html_path, output_path.parent, base_href)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(markdown, encoding="utf-8")
    return output_path


def convert_arxiv_html_to_markdown(html: str) -> str:
    return convert_arxiv_html_to_raw_markdown(html)


def write_markdown_from_arxiv_html(html_path: Path, output_path: Path) -> Path:
    return write_raw_markdown_from_arxiv_html(html_path, output_path)


def _build_citation_key_links(source_reference_catalog: Any) -> dict[str, str]:
    if source_reference_catalog is None:
        return {}
    links: dict[str, str] = {}
    for index, entry in enumerate(getattr(source_reference_catalog, "bibliography_entries", []) or [], start=1):
        key = str(getattr(entry, "key", "") or "").strip()
        if not key:
            continue
        links[key] = _format_citation_key_link(entry=entry, anchor=f"bib-{index}")
    return links


def _format_citation_key_link(*, entry: Any, anchor: str) -> str:
    year = getattr(entry, "year", None)
    year_label = str(year) if year is not None else "ref"
    citation_year = f"[{year_label}](#^{anchor})"
    authors = list(getattr(entry, "authors", []) or [])
    if not authors:
        return citation_year
    first = authors[0].strip()
    surname = first.split(",", 1)[0].strip() if "," in first else first.split()[-1].strip()
    if len(authors) == 1:
        return f"{surname}, {citation_year}"
    return f"{surname} et al., {citation_year}"
