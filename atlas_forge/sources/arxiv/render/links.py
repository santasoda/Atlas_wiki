from __future__ import annotations

import re

from bs4.element import Tag

from .context import RenderContext


INTERNAL_ARXIV_HTML_RE = re.compile(r"^https?://arxiv\.org/html/[^#]+(#.+)$")


def build_canonical_id_map(article: Tag) -> dict[str, str]:
    mapping: dict[str, str] = {}

    def walk(node: Tag, current_anchor: str) -> None:
        node_id = str(node.get("id", "")).strip()
        canonical_anchor = current_anchor

        if node_id and _is_semantic_anchor(node):
            canonical_anchor = node_id
        if node_id:
            mapping[node_id] = canonical_anchor or node_id

        for child in node.children:
            if isinstance(child, Tag):
                walk(child, canonical_anchor)

    walk(article, "")
    return mapping


def build_panel_reference_map(article: Tag) -> dict[tuple[str, str], str]:
    mapping: dict[tuple[str, str], str] = {}
    for parent_id, children in build_panel_children_map(article).items():
        for label, child_id, _caption in children:
            if label:
                mapping[(parent_id, label)] = child_id
    return mapping


def build_panel_children_map(article: Tag) -> dict[str, list[tuple[str, str, str]]]:
    mapping: dict[str, list[tuple[str, str, str]]] = {}
    for parent in article.find_all("figure"):
        parent_id = str(parent.get("id", "")).strip()
        if not parent_id:
            continue
        panels = [
            child
            for child in parent.find_all("figure")
            if child is not parent and "ltx_figure_panel" in child.get("class", [])
        ]
        if len(panels) < 2:
            continue
        children: list[tuple[str, str, str]] = []
        for panel in panels:
            panel_id = str(panel.get("id", "")).strip()
            if not panel_id:
                continue
            caption = panel.find("figcaption")
            caption_text = caption.get_text(" ", strip=True) if caption is not None else ""
            panel_label = _extract_panel_label(caption_text)
            children.append((panel_label, panel_id, caption_text))
        if children:
            mapping[parent_id] = children
    return mapping


def build_semantic_anchor_map(article: Tag) -> dict[str, str]:
    mapping: dict[str, str] = {}

    for section in article.find_all("section"):
        title = section.find(["h2", "h3", "h4", "h5", "h6"], class_=re.compile(r"ltx_title"), recursive=False)
        if title is None:
            continue
        anchor = str(section.get("id") or title.get("id") or "").strip()
        if not anchor:
            continue
        number = _extract_heading_number(title.get_text(" ", strip=True))
        if number:
            mapping[anchor] = f"sec-{number.lower().replace('.', '-')}"

    for figure in article.find_all("figure"):
        anchor = str(figure.get("id", "")).strip()
        if not anchor:
            continue
        classes = set(figure.get("class", []))
        caption = figure.find("figcaption", recursive=False)
        if caption is not None:
            kind_num = _extract_object_kind_and_label(caption.get_text(" ", strip=True))
            if kind_num is not None:
                kind, number = kind_num
                mapping[anchor] = f"{kind}-{number.lower().replace('.', '-')}"
                continue
        algorithm_caption = figure.find("p", class_="ltx_p")
        if algorithm_caption is not None:
            kind_num = _extract_object_kind_and_label(algorithm_caption.get_text(" ", strip=True))
            if kind_num is not None:
                kind, number = kind_num
                mapping[anchor] = f"{kind}-{number.lower().replace('.', '-')}"
                continue
        if "ltx_float_algorithm" in classes:
            kind_num = _extract_object_kind_and_label(figure.get_text(" ", strip=True))
            if kind_num is not None:
                kind, number = kind_num
                mapping[anchor] = f"{kind}-{number.lower().replace('.', '-')}"
                continue

    for equation in article.select("table.ltx_equation, table.ltx_equationgroup"):
        anchor = str(equation.get("id", "")).strip()
        if not anchor:
            continue
        label = equation.select_one(".ltx_tag_equation, .ltx_tag_equationgroup")
        if label is None:
            continue
        number = _extract_equation_number(label.get_text(" ", strip=True))
        if number:
            mapping[anchor] = f"eq-{number.replace('.', '-')}"

    for item in article.select("li.ltx_bibitem"):
        anchor = str(item.get("id", "")).strip()
        if not anchor:
            continue
        bib_num = _extract_bibliography_number(anchor)
        mapping[anchor] = f"bib-{bib_num}" if bib_num else f"bib-{obsidian_block_id(anchor).lower()}"

    return mapping


def normalize_href(href: str, context: RenderContext | None = None) -> str:
    href = href.strip()
    if not href:
        return ""

    match = INTERNAL_ARXIV_HTML_RE.match(href)
    if match:
        href = match.group(1)

    if href.startswith("#") and context is not None:
        anchor = href[1:]
        canonical_anchor = context.canonical_ids.get(anchor, anchor)
        return f"#{canonical_anchor}"
    return href


def remap_panel_href(label: str, href: str, context: RenderContext | None = None) -> str:
    if not href.startswith("#") or context is None:
        return href
    anchor = href[1:]
    label_key = _extract_panel_label(label)
    if not label_key:
        return href
    remapped = context.panel_reference_map.get((anchor, label_key))
    if remapped:
        return f"#{remapped}"
    return href


def obsidian_block_id(anchor: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", anchor).strip("-")
    return cleaned or "block"


def block_marker(anchor: str, context: RenderContext | None = None) -> str:
    return f"^{semantic_anchor_id(anchor, context)}"


def format_link(label: str, href: str, context: RenderContext | None = None) -> str:
    if not href:
        return label
    if href.startswith("#"):
        return f"[{_escape_markdown_link_label(label)}](#^{semantic_anchor_id(href[1:], context)})"
    return href


def semantic_anchor_id(anchor: str, context: RenderContext | None = None) -> str:
    if context is not None:
        semantic = context.semantic_anchor_map.get(anchor)
        if semantic:
            return semantic.lower()
    return obsidian_block_id(anchor).lower()


def _escape_markdown_link_label(text: str) -> str:
    return text.replace("]", "\\]")


def _is_semantic_anchor(node: Tag) -> bool:
    classes = set(node.get("class", []))
    if node.name == "section":
        return True
    if node.name == "figure" and classes.intersection({"ltx_table", "ltx_figure", "ltx_float_algorithm"}):
        return True
    if node.name == "li" and "ltx_bibitem" in classes:
        return True
    if node.name == "table" and classes.intersection({"ltx_equation", "ltx_equationgroup"}):
        return True
    if node.name == "div" and "ltx_listing" in classes:
        return True
    return False


def _extract_panel_label(text: str) -> str:
    match = re.search(r"\b(?:Figure|Table)\s+([0-9A-Za-z.]+)\b", text)
    if match:
        return match.group(1)
    stripped = text.strip()
    if re.fullmatch(r"[0-9A-Za-z.]+", stripped):
        return stripped
    return ""


def _extract_heading_number(text: str) -> str:
    stripped = text.strip()
    match = re.match(r"^(\d+(?:\.\d+)*)\b", stripped)
    if match:
        return match.group(1)
    appendix_match = re.match(r"^(?:Appendix\s+)?([A-Z](?:\.\d+)*)\b", stripped)
    if appendix_match:
        return appendix_match.group(1)
    return ""


def _extract_object_kind_and_label(text: str) -> tuple[str, str] | None:
    match = re.search(r"\b(Figure|Table|Algorithm)\s+([0-9A-Za-z.]+)\b", text)
    if not match:
        return None
    kind = {"Figure": "fig", "Table": "tbl", "Algorithm": "alg"}[match.group(1)]
    return kind, match.group(2)


def _extract_equation_number(text: str) -> str:
    match = re.search(r"\(([^()]+)\)", text)
    return match.group(1).strip() if match else ""


def _extract_bibliography_number(anchor: str) -> str:
    match = re.search(r"bib[.-]?bib(\d+)", anchor, re.IGNORECASE)
    return match.group(1) if match else ""
