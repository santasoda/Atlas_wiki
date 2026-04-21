from __future__ import annotations

from collections.abc import Callable

from bs4.element import Tag

from .context import RenderContext


RenderBlock = Callable[[Tag, RenderContext], list[str]]
RenderInline = Callable[[Tag, RenderContext], str]


def render_article(
    article: Tag,
    context: RenderContext,
    *,
    render_block: RenderBlock,
    render_inline_contents: RenderInline,
) -> list[str]:
    lines: list[str] = []

    title_node = article.select_one("h1.ltx_title_document")
    if title_node is None:
        raise ValueError("Could not find document title")
    lines.append(f"# {render_inline_contents(title_node, context).strip()}")
    lines.append("")

    abstract_node = article.select_one("div.ltx_abstract")
    if abstract_node is not None:
        lines.extend(_render_abstract(abstract_node, context, render_inline_contents=render_inline_contents))

    skip_nodes = {title_node, abstract_node}
    for child in article.children:
        if not isinstance(child, Tag):
            continue
        if child in skip_nodes:
            continue
        if "ltx_authors" in child.get("class", []):
            continue
        if "ltx_dates" in child.get("class", []):
            continue
        if "ltx_keywords" in child.get("class", []):
            continue
        if _is_standalone_contact_block(child, context, render_inline_contents=render_inline_contents):
            continue
        lines.extend(render_block(child, context))

    if context.footnote_order:
        lines.append("")
        for footnote_id in context.footnote_order:
            lines.append(f"[^{footnote_id}]: {context.footnotes[footnote_id]}")

    return lines


def _render_abstract(abstract_node: Tag, context: RenderContext, *, render_inline_contents: RenderInline) -> list[str]:
    lines = ["## Abstract", ""]
    for paragraph in abstract_node.find_all("p", class_="ltx_p", recursive=False):
        text = render_inline_contents(paragraph, context).strip()
        if text:
            lines.append(text)
            lines.append("")
    return lines


def _is_standalone_contact_block(node: Tag, context: RenderContext, *, render_inline_contents: RenderInline) -> bool:
    classes = set(node.get("class", []))
    candidates: list[Tag] = []
    if node.name == "p" and "ltx_p" in classes:
        candidates = [node]
    elif node.name == "div" and "ltx_para" in classes:
        paragraphs = [child for child in node.find_all("p", class_="ltx_p", recursive=False)]
        if len(paragraphs) == 1:
            candidates = paragraphs
    if not candidates:
        return False
    text = render_inline_contents(candidates[0], context).strip()
    return bool(text) and " " not in text and "@" in text and "." in text
