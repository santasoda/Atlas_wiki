from __future__ import annotations

import html
import re

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from .common import escape_markdown_text, strip_outer_markdown_emphasis, wrap_fenced_block
from .context import RenderContext
from .inline import render_inline_contents, render_listing
from .links import block_marker, normalize_href
from .math import math_tex, strip_leading_displaystyle, tag_from_equation_label
from ..source_fallback import render_source_table_html_from_ir


def render_block(node: Tag, context: RenderContext) -> list[str]:
    classes = set(node.get("class", []))

    if node.name == "section" and "ltx_bibliography" in classes:
        return _render_bibliography(node, context)

    if node.name == "section":
        return _render_section(node, context)

    if node.name == "div" and "ltx_para" in classes:
        if node.find("foreignobject") is not None:
            return _render_foreignobject_block(node, context)
        return _render_container(node, context)

    if node.name == "p" and "ltx_p" in classes:
        text = render_inline_contents(node, context).strip()
        return [text, ""] if text else []

    if node.name == "ul" and "ltx_itemize" in classes:
        return _render_list(node, context, ordered=False)

    if node.name == "ol" and "ltx_enumerate" in classes:
        return _render_list(node, context, ordered=True)

    if node.name == "li" and "ltx_item" in classes:
        return _render_list_item(node, context, prefix="-")

    if node.name == "figure" and "ltx_table" in classes:
        return _render_table_figure(node, context)

    if node.name == "figure" and "ltx_figure" in classes:
        return _render_figure(node, context)

    if node.name == "figure" and "ltx_float_algorithm" in classes:
        source_lines = _render_source_first_algorithm(node, context)
        if source_lines:
            return source_lines
        return _render_algorithm(node, context)

    if node.name == "table" and ("ltx_equation" in classes or "ltx_equationgroup" in classes):
        return _render_equation_block(node, context)

    if node.name == "div" and "ltx_listing" in classes:
        return render_listing(node)

    return _render_container(node, context)


def _render_section(section: Tag, context: RenderContext) -> list[str]:
    lines: list[str] = []

    title = section.find(["h2", "h3", "h4", "h5", "h6"], class_=re.compile(r"ltx_title"), recursive=False)
    if title is not None:
        anchor = section.get("id") or title.get("id")
        heading_level = {"h2": "##", "h3": "###", "h4": "####", "h5": "#####", "h6": "######"}[title.name]
        heading_text = render_inline_contents(title, context).strip()
        marker = f" {block_marker(anchor, context)}" if anchor and _should_keep_section_anchor(title, section, heading_text) else ""
        lines.append(f"{heading_level} {heading_text}{marker}")
        lines.append("")

    lines.extend(_render_children(section, context, skip={title} if title is not None else set()))
    return lines


def _render_container(node: Tag, context: RenderContext) -> list[str]:
    return _render_children(node, context)


def _render_list(node: Tag, context: RenderContext, *, ordered: bool) -> list[str]:
    lines: list[str] = []
    counter = 1
    for child in node.children:
        if not isinstance(child, Tag):
            continue
        if child.name == "li" and "ltx_item" in child.get("class", []):
            prefix = f"{counter}." if ordered else "-"
            lines.extend(_render_list_item(child, context, prefix=prefix))
            if ordered:
                counter += 1
    return lines


def _render_list_item(node: Tag, context: RenderContext, *, prefix: str) -> list[str]:
    text = _extract_list_item_text(node, context)
    if not text:
        return []
    return [f"{prefix} {text}", ""]


def _extract_list_item_text(node: Tag, context: RenderContext) -> str:
    parts: list[str] = []
    for child in node.children:
        if not isinstance(child, Tag):
            continue
        child_classes = set(child.get("class", []))
        if "ltx_tag_item" in child_classes:
            continue
        if child.name == "div" and "ltx_para" in child_classes:
            for paragraph in child.select("p.ltx_p"):
                text = render_inline_contents(paragraph, context).strip()
                if text:
                    parts.append(text)
            continue
        if child.name == "p" and "ltx_p" in child_classes:
            text = render_inline_contents(child, context).strip()
            if text:
                parts.append(text)
            continue
        text = child.get_text(" ", strip=True)
        if text:
            parts.append(text)
    return " ".join(parts).strip()


def _render_bibliography(section: Tag, context: RenderContext) -> list[str]:
    lines = ["## References", ""]
    for item in section.select("li.ltx_bibitem"):
        anchor = item.get("id")
        text = render_inline_contents(item, context).strip()
        text = _remove_reverse_citations(text)
        if text:
            marker = f" {block_marker(anchor, context)}" if anchor else ""
            lines.append(f"- {text}{marker}")
    lines.append("")
    return lines


def _render_table_figure(node: Tag, context: RenderContext) -> list[str]:
    panel_figures = _find_panel_child_figures(node)
    if panel_figures:
        lines: list[str] = []
        for child in panel_figures:
            lines.extend(_render_panel_child_figure(child, context))
        return lines

    lines: list[str] = []
    anchor = node.get("id")
    caption = node.find("figcaption")
    table = node.find("table")

    if caption is not None:
        caption_text = render_inline_contents(caption, context).strip()
        if caption_text:
            if anchor:
                caption_text = f"{caption_text} {block_marker(anchor, context)}"
            lines.append(caption_text)
            lines.append("")

    if table is not None:
        lines.append(_sanitize_table_html(table, context))
        lines.append("")
        return lines

    source_table = _source_table_by_number(
        _extract_caption_number(render_inline_contents(caption, context).strip()) if caption is not None else "",
        context,
    )
    object_needs = context.object_needs
    if source_table is not None and (
        object_needs is None or not anchor or object_needs.needs_source_for_table(anchor)
    ):
        lines.append(_render_source_table(source_table))
        lines.append("")
    return lines


def _render_figure(node: Tag, context: RenderContext) -> list[str]:
    panel_figures = _find_panel_child_figures(node)
    if panel_figures:
        lines: list[str] = []
        for child in panel_figures:
            lines.extend(_render_panel_child_figure(child, context))
        return lines

    lines: list[str] = []
    anchor = node.get("id")
    caption = node.find("figcaption")
    images = node.find_all("img", recursive=False)
    if not images:
        images = node.find_all("img")
    listings = node.find_all("div", class_="ltx_listing")
    prefigure_blocks = _render_prefigure_text_blocks(node, context)
    if not prefigure_blocks:
        prefigure_blocks = _source_figure_text_blocks(anchor, context)

    if prefigure_blocks:
        lines.extend(prefigure_blocks)
        if lines and lines[-1] != "":
            lines.append("")

    for image in images:
        src = image.get("src", "")
        alt = _resolve_image_alt(image, caption, context)
        if src:
            lines.append(f"![{escape_markdown_text(alt)}]({normalize_href(src, context)})")

    if caption is not None:
        caption_text = render_inline_contents(caption, context).strip()
        if caption_text:
            if images:
                lines.append("")
            if anchor:
                caption_text = f"{caption_text} {block_marker(anchor, context)}"
            lines.append(caption_text)
    algorithm_caption = _find_algorithm_caption(node, context)
    if not images and listings and algorithm_caption is not None:
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend(
            _render_algorithm_from_paragraph(
                algorithm_caption,
                listings[0],
                context,
                preferred_anchor=anchor,
            )
        )
    elif not images and listings:
        if lines and lines[-1] != "":
            lines.append("")
        for listing in listings:
            lines.extend(render_listing(listing))
    elif anchor and lines and caption is None:
        lines.append(block_marker(anchor, context))
    if lines:
        lines.append("")
    return lines


def _render_algorithm(node: Tag, context: RenderContext) -> list[str]:
    lines: list[str] = []
    anchor = node.get("id")
    caption = node.find("figcaption")
    listing = node.find("div", class_="ltx_listing")
    caption_text_for_lookup = ""

    if caption is not None:
        tag_text = ""
        tag_node = caption.select_one(".ltx_tag_float")
        if tag_node is not None:
            tag_text = strip_outer_markdown_emphasis(render_inline_contents(tag_node, context).strip())
        full_text = render_inline_contents(caption, context).strip()
        caption_text_for_lookup = full_text
        source_caption = _source_caption_by_kind_number("alg", _extract_caption_number(full_text), context)
        if source_caption and tag_text:
            full_text = f"{tag_text} {source_caption}".strip()
        if tag_text:
            full_text = full_text.replace(f"**{tag_text}**", tag_text, 1)
        if tag_text and full_text.startswith(tag_text):
            remainder = full_text[len(tag_text) :].strip()
            caption_line = f"**{tag_text}.** {remainder}".rstrip()
            if anchor:
                caption_line = f"{caption_line} {block_marker(anchor, context)}"
            lines.append(caption_line)
        elif full_text:
            if anchor:
                full_text = f"{full_text} {block_marker(anchor, context)}"
            lines.append(full_text)
        lines.append("")
    else:
        fallback_text = node.get_text(" ", strip=True)
        fallback_number = _extract_caption_number(fallback_text)
        source_algorithm = _source_algorithm_by_number(fallback_number, context)
        if source_algorithm is None:
            evidence = context.source_evidence
            algorithms = getattr(evidence, "algorithms", []) if evidence is not None else []
            if len(algorithms) == 1:
                source_algorithm = algorithms[0]
                fallback_number = getattr(source_algorithm, "number", "") or fallback_number
        source_caption = _source_caption_by_kind_number("alg", fallback_number, context)
        caption_body = source_caption or (getattr(source_algorithm, "caption", "") or "").strip()
        if fallback_number and (caption_body or source_algorithm is not None):
            caption_text_for_lookup = f"Algorithm {fallback_number}"
            caption_line = f"**Algorithm {fallback_number}.**"
            if caption_body:
                caption_text_for_lookup = f"{caption_text_for_lookup} {caption_body}".strip()
                caption_line = f"{caption_line} {caption_body}".rstrip()
            if anchor:
                caption_line = f"{caption_line} {block_marker(anchor, context)}"
            lines.append(caption_line)
            lines.append("")

    source_algorithm = _source_algorithm_by_number(_extract_caption_number(caption_text_for_lookup), context)
    if source_algorithm is not None:
        lines.extend(_render_source_algorithm_body(source_algorithm))
    elif listing is not None:
        lines.extend(render_listing(listing, context=context, live=True))
    return lines


def _render_source_first_algorithm(node: Tag, context: RenderContext) -> list[str]:
    fallback_text = node.get_text(" ", strip=True)
    fallback_number = _extract_caption_number(fallback_text)
    source_algorithm = _source_algorithm_by_number(fallback_number, context)
    if source_algorithm is None:
        evidence = context.source_evidence
        algorithms = getattr(evidence, "algorithms", []) if evidence is not None else []
        if len(algorithms) == 1:
            source_algorithm = algorithms[0]
            fallback_number = getattr(source_algorithm, "number", "") or fallback_number
    if source_algorithm is None or not fallback_number:
        return []

    caption_body = (getattr(source_algorithm, "caption", "") or "").strip()
    if not caption_body:
        match = re.search(rf"Algorithm\s+{re.escape(fallback_number)}\s*(.*?)\s*(?:\b1:|$)", fallback_text)
        caption_body = (match.group(1).strip() if match is not None else "").strip()

    lines: list[str] = []
    caption_line = f"**Algorithm {fallback_number}.**"
    if caption_body:
        caption_line = f"{caption_line} {caption_body}".rstrip()
    anchor = node.get("id")
    if anchor:
        caption_line = f"{caption_line} {block_marker(anchor, context)}"
    lines.append(caption_line)
    lines.append("")
    lines.extend(_render_source_algorithm_body(source_algorithm))
    lines.append("")
    return lines


def _render_equation_block(node: Tag, context: RenderContext) -> list[str]:
    lines: list[str] = []
    anchor = node.get("id")

    classes = set(node.get("class", []))
    if "ltx_equationgroup" in classes:
        row_texes: list[str] = []
        for row in node.select("tr.ltx_equation"):
            tex = None
            for math in row.find_all("math"):
                tex = math_tex(math)
                if tex:
                    break
            if tex:
                row_texes.append(strip_leading_displaystyle(tex))
        eqno = node.select_one(".ltx_tag_equationgroup, .ltx_tag_equation")
        tag_text = render_inline_contents(eqno, RenderContext()).strip() if eqno is not None else ""
        if row_texes:
            lines.append("$$")
            lines.append("\\begin{aligned}")
            lines.append(" \\\\\n".join(row_texes))
            lines.append("\\end{aligned}")
            if tag_text:
                lines.append(tag_from_equation_label(tag_text))
            lines.append("$$")
            if anchor and tag_text:
                lines.append(block_marker(anchor, context))
            lines.append("")
        return lines

    tex = None
    for math in node.find_all("math"):
        tex = math_tex(math)
        if tex:
            break
    if tex:
        lines.append("$$")
        lines.append(tex)
        eqno = node.select_one(".ltx_tag_equation, .ltx_tag_equationgroup")
        tag_text = render_inline_contents(eqno, RenderContext()).strip() if eqno is not None else ""
        if tag_text:
            lines.append(tag_from_equation_label(tag_text))
        lines.append("$$")
        if anchor and tag_text:
            lines.append(block_marker(anchor, context))
        lines.append("")
    return lines


def _render_foreignobject_block(node: Tag, context: RenderContext) -> list[str]:
    listings = node.select(".ltx_listing")
    if listings:
        lines: list[str] = []
        seen: set[int] = set()
        for listing in listings:
            marker = id(listing)
            if marker in seen:
                continue
            seen.add(marker)
            lines.extend(render_listing(listing, context=context, live=False))
        if lines:
            return lines

    code_lines = _extract_foreignobject_code_lines(node)
    if code_lines:
        return wrap_fenced_block(code_lines, info="text")

    lines: list[str] = []
    previous = ""
    for paragraph in node.select(".ltx_p"):
        text = render_inline_contents(paragraph, context).strip()
        if not text or text == previous:
            continue
        lines.append(text)
        lines.append("")
        previous = text
    return lines


def _extract_foreignobject_code_lines(node: Tag) -> list[str]:
    typewriter_count = len(node.select(".ltx_font_typewriter"))
    if typewriter_count < 8:
        return []

    raw_lines = node.get_text("\n", strip=True).splitlines()
    lines: list[str] = []
    for raw_line in raw_lines:
        text = raw_line
        text = text.replace("\xa0", " ")
        text = re.sub(r"\s+", " ", text).strip()
        text = re.sub(r"^\d+\s*", "", text)
        if not text:
            continue
        text = text.replace("‘‘‘", "```").replace("’’’", "```")
        lines.append(text)

    deduped: list[str] = []
    previous = ""
    for line in lines:
        if line == previous:
            continue
        deduped.append(line)
        previous = line
    if len(deduped) < 4:
        return []
    return deduped


def _remove_reverse_citations(text: str) -> str:
    return re.sub(r"\s*Cited by:\s*.*$", "", text).strip()


def _render_children(node: Tag, context: RenderContext, *, skip: set[Tag] | None = None) -> list[str]:
    skip = skip or set()
    children = [child for child in node.children if isinstance(child, Tag) and child not in skip]
    lines: list[str] = []
    index = 0
    while index < len(children):
        child = children[index]
        if (
            index + 1 < len(children)
            and _looks_like_algorithm_caption(child, context)
            and children[index + 1].name == "div"
            and "ltx_listing" in children[index + 1].get("class", [])
        ):
            lines.extend(_render_algorithm_from_paragraph(child, children[index + 1], context))
            index += 2
            continue
        lines.extend(render_block(child, context))
        index += 1
    return lines


def _looks_like_algorithm_caption(node: Tag, context: RenderContext) -> bool:
    if node.name != "p" or "ltx_p" not in node.get("class", []):
        return False
    text = render_inline_contents(node, context).strip()
    return bool(re.match(r"^Algorithm\s+\d+\b", _strip_markdown_emphasis(text)))


def _render_algorithm_from_paragraph(
    caption_node: Tag,
    listing_node: Tag,
    context: RenderContext,
    *,
    preferred_anchor: str | None = None,
) -> list[str]:
    lines: list[str] = []
    anchor = preferred_anchor or caption_node.get("id") or listing_node.get("id")
    caption_text = _strip_markdown_emphasis(render_inline_contents(caption_node, context).strip())
    match = re.match(r"^(Algorithm\s+\d+)\s+(.*)$", caption_text)
    if match:
        label, remainder = match.groups()
        source_caption = _source_caption_by_kind_number("alg", _extract_caption_number(label), context)
        if source_caption:
            remainder = source_caption
        caption_line = f"**{label}.** {remainder}".rstrip()
    else:
        caption_line = caption_text
    if caption_line:
        if anchor:
            algorithm_match = re.match(r"^\*\*Algorithm\s+([0-9A-Za-z.]+)\.\*\*", caption_line)
            if algorithm_match:
                caption_line = f"{caption_line} ^alg-{algorithm_match.group(1).lower().replace('.', '-')}"
            else:
                caption_line = f"{caption_line} {block_marker(anchor, context)}"
        lines.append(caption_line)
        lines.append("")
    source_algorithm = _source_algorithm_by_number(_extract_caption_number(caption_text), context)
    if source_algorithm is not None:
        lines.extend(_render_source_algorithm_body(source_algorithm))
    else:
        lines.extend(render_listing(listing_node, context=context, live=True))
    return lines


def _should_keep_section_anchor(title: Tag, section: Tag, heading_text: str) -> bool:
    classes = set(section.get("class", []))
    if "ltx_paragraph" in classes:
        return False
    if title.name in {"h2", "h3"}:
        return True
    return bool(re.match(r"^(?:Appendix\s+)?(?:[A-Z](?:\.\d+)*|\d+(?:\.\d+)+)\b", heading_text.strip()))


def _strip_markdown_emphasis(text: str) -> str:
    return text.replace("**", "").strip()


def _find_algorithm_caption(node: Tag, context: RenderContext) -> Tag | None:
    for paragraph in node.find_all("p", class_="ltx_p"):
        text = _strip_markdown_emphasis(render_inline_contents(paragraph, context).strip())
        if re.match(r"^Algorithm\s+\d+\b", text):
            return paragraph
    return None


def _find_panel_child_figures(node: Tag) -> list[Tag]:
    return [
        child
        for child in node.find_all("figure")
        if child is not node and "ltx_figure_panel" in child.get("class", [])
    ]


def _render_panel_child_figure(node: Tag, context: RenderContext) -> list[str]:
    if node.find("table") is not None:
        return _render_table_figure(node, context)
    return _render_figure_without_panels(node, context)


def _render_figure_without_panels(node: Tag, context: RenderContext) -> list[str]:
    lines: list[str] = []
    anchor = node.get("id")
    caption = node.find("figcaption")
    images = node.find_all("img", recursive=False)
    if not images:
        images = node.find_all("img")
    listings = node.find_all("div", class_="ltx_listing")

    for image in images:
        src = image.get("src", "")
        alt = _resolve_image_alt(image, caption, context)
        if src:
            lines.append(f"![{escape_markdown_text(alt)}]({normalize_href(src, context)})")

    if caption is not None:
        caption_text = render_inline_contents(caption, context).strip()
        if caption_text:
            if images:
                lines.append("")
            if anchor:
                caption_text = f"{caption_text} {block_marker(anchor, context)}"
            lines.append(caption_text)
    algorithm_caption = _find_algorithm_caption(node, context)
    if not images and listings and algorithm_caption is not None:
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend(
            _render_algorithm_from_paragraph(
                algorithm_caption,
                listings[0],
                context,
                preferred_anchor=anchor,
            )
        )
    elif not images and listings:
        if lines and lines[-1] != "":
            lines.append("")
        for listing in listings:
            lines.extend(render_listing(listing))
    elif anchor and lines and caption is None:
        lines.append(block_marker(anchor, context))
    if lines:
        lines.append("")
    return lines


def _resolve_image_alt(image: Tag, caption: Tag | None, context: RenderContext) -> str:
    alt = image.get("alt", "").strip()
    if alt and alt.lower() != "refer to caption":
        return alt
    if caption is not None:
        caption_text = _source_caption_for_object(caption, context)
        if not caption_text:
            caption_soup = BeautifulSoup(str(caption), "html.parser")
            caption_root = caption_soup.find("figcaption") or caption_soup
            for tag in caption_root.select(".ltx_tag, cite, a"):
                tag.decompose()
            caption_text = caption_root.get_text(" ", strip=True)
        caption_text = _clean_alt_caption(caption_text)
        if caption_text:
            return caption_text
    return alt or "figure"


def _sanitize_table_html(table: Tag, context: RenderContext) -> str:
    soup = BeautifulSoup(str(table), "html.parser")
    root = soup.find("table")
    if root is None:
        return str(table)
    root.attrs = {}

    allowed_tags = {"table", "thead", "tbody", "tr", "th", "td", "span", "strong", "em", "u", "sup", "sub", "br", "code", "cite", "a", "math"}
    for node in list(root.descendants):
        if not isinstance(node, Tag):
            continue
        if node.name not in allowed_tags:
            node.replace_with(node.get_text(" ", strip=False))
            continue
        if node.name == "math":
            tex = math_tex(node)
            if tex:
                node.replace_with(NavigableString(f"${tex}$"))
            else:
                node.replace_with(NavigableString(node.get_text(" ", strip=True)))
            continue
        if node.name in {"cite", "a"}:
            node.replace_with(NavigableString(node.get_text(" ", strip=True)))
            continue
        if node.name in {"table", "thead", "tbody", "tr"}:
            node.attrs = {}
            continue
        if node.name in {"th", "td"}:
            if node.name == "td" and "ltx_th" in node.get("class", []):
                node.name = "th"
            keep: dict[str, str] = {}
            for attr in ("rowspan", "colspan"):
                if node.has_attr(attr):
                    keep[attr] = str(node[attr])
            cell_style = _semantic_table_cell_style(node)
            if cell_style:
                keep["style"] = cell_style
            node.attrs = keep
            continue
        if node.name == "span":
            content = _render_html_safe_inline(node, context)
            replacement = _render_inline_span_for_html(content, node)
            replacement = _compact_sanitized_inline_html(replacement)
            node.replace_with(BeautifulSoup(replacement, "html.parser"))
            continue
        if node.name in {"strong", "em", "u", "sup", "sub", "br", "code"}:
            node.attrs = {}

    _promote_native_table_headers(root, soup)

    html = str(root)
    html = re.sub(r"\s{2,}", " ", html)
    html = re.sub(r"\s+([,.;:])", r"\1", html)
    html = re.sub(r"\(\s+", "(", html)
    html = re.sub(r"\s+\)", ")", html)
    html = re.sub(r">\s+<", "><", html)
    return html


def _render_inline_span_for_html(content: str, node: Tag) -> str:
    classes = set(node.get("class", []))
    style_match = ""
    style = node.get("style", "").strip()
    fg = re.search(r"--ltx-fg-color:\s*(#[0-9A-Fa-f]{6})", style)
    bg = re.search(r"--ltx-bg-color:\s*(#[0-9A-Fa-f]{6})", style)
    style_parts: list[str] = []
    if fg:
        style_parts.append(f"color: {fg.group(1)};")
    if bg:
        style_parts.append(f"background-color: {bg.group(1)};")
    style_match = f' style="{" ".join(style_parts)}"' if style_parts else ""

    if "ltx_font_typewriter" in classes:
        visible_text = node.get_text(" ", strip=True)
        visible_text = re.sub(r"\s+", " ", visible_text).strip()
        if visible_text:
            content = html.escape(visible_text)
        content = f"<code>{content}</code>"
    if "ltx_framed_underline" in classes or "ltx_font_underline" in classes:
        content = f"<u>{content}</u>"
    if "ltx_font_bold" in classes:
        content = f"<strong>{content}</strong>"
    if "ltx_font_italic" in classes:
        content = f"<em>{content}</em>"

    if style_match:
        return f"<span{style_match}>{content}</span>"
    return content


def _semantic_table_cell_style(node: Tag) -> str:
    classes = set(node.get("class", []))
    style = node.get("style", "").strip()
    parts: list[str] = []

    bg = re.search(r"--ltx-bg-color:\s*(#[0-9A-Fa-f]{6})", style)
    fg = re.search(r"--ltx-fg-color:\s*(#[0-9A-Fa-f]{6})", style)
    if bg:
        parts.append(f"background-color: {bg.group(1)};")
    if fg:
        parts.append(f"color: {fg.group(1)};")

    if "ltx_align_center" in classes:
        parts.append("text-align: center;")
    elif "ltx_align_right" in classes:
        parts.append("text-align: right;")
    elif "ltx_align_left" in classes:
        parts.append("text-align: left;")

    return " ".join(parts)


def _render_html_safe_inline(node: Tag, context: RenderContext) -> str:
    parts: list[str] = []
    for child in node.children:
        parts.append(_render_html_safe_inline_node(child, context))
    return "".join(parts).strip()


def _render_html_safe_inline_node(node: object, context: RenderContext) -> str:
    if isinstance(node, NavigableString):
        return html.escape(str(node))
    if not isinstance(node, Tag):
        return ""

    classes = set(node.get("class", []))
    if node.name == "math":
        return html.escape(_render_html_safe_math(node))
    if node.name in {"cite", "a"}:
        return html.escape(node.get_text(" ", strip=True))
    if node.name == "br":
        return "<br/>"

    content = "".join(_render_html_safe_inline_node(child, context) for child in node.children)

    if "ltx_font_typewriter" in classes:
        return f"<code>{content}</code>"
    if node.name == "u" or {"ltx_framed_underline", "ltx_font_underline"}.intersection(classes):
        return f"<u>{content}</u>"
    if node.name in {"strong", "b"} or "ltx_font_bold" in classes:
        return f"<strong>{content}</strong>"
    if node.name in {"em", "i"} or "ltx_font_italic" in classes:
        return f"<em>{content}</em>"

    semantic_style = ""
    style = node.get("style", "").strip()
    fg = re.search(r"--ltx-fg-color:\s*(#[0-9A-Fa-f]{6})", style)
    bg = re.search(r"--ltx-bg-color:\s*(#[0-9A-Fa-f]{6})", style)
    style_parts: list[str] = []
    if fg:
        style_parts.append(f"color: {fg.group(1)};")
    if bg:
        style_parts.append(f"background-color: {bg.group(1)};")
    if style_parts:
        semantic_style = f' style="{" ".join(style_parts)}"'
    if semantic_style:
        return f"<span{semantic_style}>{content}</span>"
    return content


def _render_html_safe_math(node: Tag) -> str:
    tex = math_tex(node).strip()
    if tex == r"\uparrow":
        return "↑"
    if tex == r"\downarrow":
        return "↓"
    if tex:
        return f"${tex}$"
    visible = node.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", visible).strip()

def _promote_native_table_headers(root: Tag, soup: BeautifulSoup) -> None:
    if root.find("thead", recursive=False) is not None:
        return

    direct_sections = [child for child in root.children if isinstance(child, Tag) and child.name in {"tbody", "tr"}]
    rows: list[Tag] = []
    for section in direct_sections:
        if section.name == "tbody":
            rows.extend([row for row in section.children if isinstance(row, Tag) and row.name == "tr"])
        elif section.name == "tr":
            rows.append(section)

    if not rows:
        return

    header_count = 0
    for row in rows:
        cells = [cell for cell in row.children if isinstance(cell, Tag) and cell.name in {"th", "td"}]
        if cells and all(_is_headerish_table_cell(cell) for cell in cells):
            header_count += 1
            continue
        break

    if header_count == 0:
        return

    for section in direct_sections:
        section.extract()

    thead = soup.new_tag("thead")
    tbody = soup.new_tag("tbody")
    for index, row in enumerate(rows):
        if index < header_count:
            for cell in row.find_all("td", recursive=False):
                cell.name = "th"
            thead.append(row)
        else:
            tbody.append(row)

    root.append(thead)
    if tbody.contents:
        root.append(tbody)


def _is_headerish_table_cell(cell: Tag) -> bool:
    if cell.name == "th":
        return True
    if cell.has_attr("colspan") or cell.has_attr("rowspan"):
        text = cell.get_text(" ", strip=True)
        return not bool(re.search(r"\d", text))
    if cell.find(["strong", "em"], recursive=True) is not None:
        return True
    text = cell.get_text(" ", strip=True)
    if not text:
        return True
    if re.search(r"\d", text):
        return False
    return len(text) <= 32


def _compact_sanitized_inline_html(html: str) -> str:
    fragment = BeautifulSoup(html, "html.parser")

    for span in list(fragment.find_all("span")):
        if span.attrs == {}:
            span.unwrap()
            continue

        if set(span.attrs) != {"style"}:
            continue

        style = _normalize_style_attr(span.get("style", ""))
        if not style:
            span.unwrap()
            continue

        ancestor = _nearest_same_style_span(span, style)
        if ancestor is not None:
            span.unwrap()

    return "".join(str(child) for child in fragment.contents)


def _nearest_same_style_span(node: Tag, style: str) -> Tag | None:
    parent = node.parent
    while isinstance(parent, Tag):
        if parent.name == "span" and set(parent.attrs) == {"style"}:
            if _normalize_style_attr(parent.get("style", "")) == style:
                return parent
        parent = parent.parent
    return None


def _normalize_style_attr(style: str) -> str:
    parts = [part.strip().rstrip(";") for part in style.split(";") if part.strip()]
    return "; ".join(parts)


def _source_caption_for_object(caption: Tag, context: RenderContext) -> str:
    evidence = context.source_evidence
    if evidence is None:
        return ""
    text = caption.get_text(" ", strip=True)
    match = re.search(r"\b(Figure|Table|Algorithm)\s+([0-9A-Za-z.]+)\b", text)
    if not match:
        return ""
    kind = {"Figure": "fig", "Table": "tbl", "Algorithm": "alg"}[match.group(1)]
    number = match.group(2)
    return evidence.caption_by_kind_number(kind, number)


def _source_caption_by_kind_number(kind: str, number: str, context: RenderContext) -> str:
    evidence = context.source_evidence
    if evidence is None or not number:
        return ""
    return evidence.caption_by_kind_number(kind, number)


def _source_algorithm_by_number(number: str, context: RenderContext):
    evidence = context.source_evidence
    if evidence is None or not number:
        return None
    return evidence.algorithm_by_number(number)


def _source_table_by_number(number: str, context: RenderContext):
    evidence = context.source_evidence
    if evidence is None or not number:
        return None
    return evidence.table_by_number(number)


def _render_source_table(source_table) -> str:
    header_rows = getattr(source_table, "header_rows", []) or []
    body_rows = getattr(source_table, "body_rows", []) or []
    if header_rows or body_rows:
        return render_source_table_html_from_ir(header_rows, body_rows)
    return getattr(source_table, "html", "")


def _render_source_algorithm_body(source_algorithm) -> list[str]:
    lines: list[str] = []
    if getattr(source_algorithm, "require", ""):
        lines.append(f"Require: {source_algorithm.require}")
    if getattr(source_algorithm, "ensure", ""):
        lines.append(f"Ensure: {source_algorithm.ensure}")
    for index, step in enumerate(getattr(source_algorithm, "steps", []), start=1):
        lines.append(f"`{index}:` {step}".rstrip())
    if lines:
        lines.append("")
    return lines


def _source_figure_text_blocks(anchor: str | None, context: RenderContext) -> list[str]:
    evidence = context.source_evidence
    if evidence is None or not anchor:
        return []
    object_needs = context.object_needs
    if object_needs is not None and not object_needs.needs_source_for_figure_text(anchor):
        return []
    semantic = context.semantic_anchor_map.get(anchor, "")
    target_number = semantic.removeprefix("fig-") if semantic.startswith("fig-") else ""
    block = evidence.figure_text_block_for(anchor=anchor, number=target_number)
    if block is not None:
        lines: list[str] = []
        if block.title:
            lines.append(f"**{block.title}**")
            lines.append("")
        for line in block.lines:
            lines.append(line)
            lines.append("")
        return lines
    return []


def _clean_alt_caption(text: str) -> str:
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"^(Figure|Table|Algorithm)\s+\d+:\s*", "", text).strip()
    text = re.sub(r"\$[^$]*\$", "", text)
    text = re.sub(r"\\[A-Za-z]+(?:_\{[^}]*\})?", "", text)
    text = re.sub(r"\b([A-Za-zΔ])\s+\1\b", r"\1", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:")
    return text


def _extract_caption_number(text: str) -> str:
    match = re.search(r"\b(?:Figure|Table|Algorithm)\s+([0-9A-Za-z.]+)\b", text)
    return match.group(1) if match else ""


def _render_prefigure_text_blocks(node: Tag, context: RenderContext) -> list[str]:
    lines: list[str] = []
    for child in node.children:
        if not isinstance(child, Tag):
            continue
        if child.name in {"img", "figcaption", "figure"}:
            continue
        if child.name == "div" and "ltx_listing" in child.get("class", []):
            continue
        if child.name == "div" and "ltx_block" in child.get("class", []):
            for paragraph in child.select("p.ltx_p"):
                text = render_inline_contents(paragraph, context).strip()
                if text:
                    lines.append(text)
                    lines.append("")
            continue
        if child.name == "p" and "ltx_p" in child.get("class", []):
            text = render_inline_contents(child, context).strip()
            if text:
                lines.append(text)
                lines.append("")
    return lines
