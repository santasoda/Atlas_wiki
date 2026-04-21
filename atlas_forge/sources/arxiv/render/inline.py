from __future__ import annotations

import base64
import re
import urllib.parse

from bs4.element import NavigableString, Tag

from .common import escape_markdown_text, extract_semantic_style, normalize_listing_whitespace, wrap_fenced_block
from .context import RenderContext
from .links import format_link, normalize_href, remap_panel_href
from .math import math_tex


def render_listing(node: Tag, *, context: RenderContext | None = None, live: bool = False) -> list[str]:
    context = context or RenderContext()
    downloaded_lines = _decode_listing_download_lines(node)
    if live:
        if downloaded_lines:
            return [*downloaded_lines, ""]
        lines: list[str] = []
        for line in node.select(".ltx_listingline"):
            rendered = _render_listing_line(line, context, live=True)
            if rendered:
                lines.append(rendered)
        if lines:
            lines[-1] = lines[-1].rstrip()
            lines.append("")
        return lines

    if downloaded_lines:
        return wrap_fenced_block(downloaded_lines, info="text")

    lines: list[str] = []
    for line in node.select(".ltx_listingline"):
        rendered = _render_listing_line(line, context, live=False).rstrip()
        if rendered:
            lines.append(rendered)
    return wrap_fenced_block(lines, info="text")


def _decode_listing_download_lines(node: Tag) -> list[str]:
    link = node.select_one(".ltx_listing_data a[href^='data:text/plain;base64,']")
    if link is None:
        return []
    href = str(link.get("href", "") or "")
    prefix = "data:text/plain;base64,"
    if not href.startswith(prefix):
        return []
    try:
        payload = base64.b64decode(href[len(prefix) :], validate=True).decode("utf-8", errors="ignore")
    except Exception:
        return []
    lines = [line.rstrip() for line in payload.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def render_inline_contents(node: Tag, context: RenderContext, *, in_code: bool = False) -> str:
    parts: list[str] = []
    children = list(node.children)
    panel_ref_indices = _collect_panel_ref_indices(children, context) if not in_code else {}
    panel_ref_counts: dict[str, int] = {}
    for index, child in enumerate(children):
        if isinstance(child, Tag) and child.name == "a" and not in_code:
            parts.append(
                _render_inline_link_node(
                    child,
                    context,
                    container=node,
                    sibling_nodes=children,
                    index=index,
                    panel_ref_indices=panel_ref_indices,
                    panel_ref_counts=panel_ref_counts,
                )
            )
            continue
        parts.append(_render_inline_node(child, context, in_code=in_code))
    text = "".join(parts) if in_code else _join_inline_parts(parts)
    text = text.replace("\xa0", " ")
    if in_code:
        text = re.sub(r"[ \t]+\n", "\n", text)
        return text.strip()
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s+(\[\^[^\]]+\])", r"\1", text)
    text = re.sub(r"(\()\s+", r"\1", text)
    text = re.sub(r"\s+(\))", r"\1", text)
    return text.strip()


def _render_inline_link_node(
    node: Tag,
    context: RenderContext,
    *,
    container: Tag,
    sibling_nodes: list[object],
    index: int,
    panel_ref_indices: dict[str, list[int]],
    panel_ref_counts: dict[str, int],
) -> str:
    raw_href = normalize_href(node.get("href", ""), context)
    if raw_href.startswith(("http://", "https://")):
        return raw_href
    label = render_inline_contents(node, context, in_code=False)
    label, href = _resolve_panel_reference(
        label,
        raw_href,
        context,
        container=container,
        sibling_nodes=sibling_nodes,
        index=index,
        panel_ref_indices=panel_ref_indices,
        panel_ref_counts=panel_ref_counts,
    )
    label = _normalize_object_reference_label(label=label, href=href, context=context)
    return format_link(label, href, context)


def _render_listing_line(node: Tag, context: RenderContext, *, live: bool = False) -> str:
    raw_text = "".join(_render_listing_inline_node(child, context, live=live) for child in node.children)
    indent_match = re.match(r"^(\d+:)([\s\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]*)(.*)$", raw_text)
    if indent_match:
        line_no, indent_raw, rest_raw = indent_match.groups()
        rest = normalize_listing_whitespace(rest_raw)
        indent = _normalize_listing_indent(indent_raw)
        spacer = indent or " "
        if live:
            return f"`{line_no}`{spacer}{rest}  ".rstrip()
        return f"{line_no}{spacer}{rest}".rstrip()

    text = normalize_listing_whitespace(raw_text)
    match = re.match(r"^(\d+:)( *)(.*)$", text)
    if match:
        line_no, indent, rest = match.groups()
        spacer = " " * max(1, len(indent))
        if live:
            return f"`{line_no}`{spacer}{rest}  ".rstrip()
        return f"{line_no}{spacer}{rest}".rstrip()
    return text.strip()


def _render_listing_inline_node(node: object, context: RenderContext, *, live: bool = False) -> str:
    if isinstance(node, NavigableString):
        return str(node)

    if not isinstance(node, Tag):
        return ""

    classes = set(node.get("class", []))

    if node.name == "math":
        tex = math_tex(node) or node.get_text(" ", strip=True)
        return f"${tex}$" if live and tex else tex

    if node.name == "a":
        raw_href = normalize_href(node.get("href", ""), context)
        label = "".join(_render_listing_inline_node(child, context, live=live) for child in node.children)
        href = remap_panel_href(label, raw_href, context)
        return format_link(label, href, context)

    if node.name == "cite":
        return "".join(_render_listing_inline_node(child, context, live=live) for child in node.children)

    if node.name == "span" and "ltx_note" in classes:
        footnote_id, _ = _extract_footnote(node, context)
        return f"[^{footnote_id}]"

    if node.name in {"em", "i"} or "ltx_font_italic" in classes:
        content = "".join(_render_listing_inline_node(child, context, live=live) for child in node.children).strip()
        if not live:
            return content
        return f"*{content}*" if content else ""

    if node.name in {"strong", "b"} or "ltx_font_bold" in classes:
        content = "".join(_render_listing_inline_node(child, context, live=live) for child in node.children).strip()
        if not live:
            return content
        return f"**{content}**" if content else ""

    if "ltx_font_typewriter" in classes:
        content = "".join(_render_listing_inline_node(child, context, live=live) for child in node.children).strip()
        if not live:
            return content
        return f"`{content}`" if content else ""

    if node.name == "br":
        return "\n"

    return "".join(_render_listing_inline_node(child, context, live=live) for child in node.children)


def _join_inline_parts(parts: list[str]) -> str:
    text = ""
    for part in parts:
        if not part:
            continue
        if text and _needs_inline_space(text, part):
            text += " "
        text += part
    return text


def _needs_inline_space(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left[-1].isspace() or right[0].isspace():
        return False
    if left.endswith("\n") or right.startswith("\n"):
        return False

    last = left[-1]
    first = right[0]

    if first in ",.;:!?)]}%":
        return False
    if last in "([{/":
        if last == "/" and re.search(r"https?://\S+$", left) and first.isalnum():
            return True
        return False
    if first == "(" and re.search(r"\[[^\]]+\]\([^)]*\)$", left):
        return False
    if last == "]" and first == "(":
        return False

    if last in ":;,.!?" and (first.isalnum() or first in "([`$\\*"):
        return True

    if (last.isalnum() or last in ")}]$*`") and (first.isalnum() or first in "([`$\\*"):
        return True

    return False


def _render_inline_node(node: object, context: RenderContext, *, in_code: bool = False) -> str:
    if isinstance(node, NavigableString):
        return escape_markdown_text(str(node), in_code=in_code)

    if not isinstance(node, Tag):
        return ""

    classes = set(node.get("class", []))

    if node.name == "math":
        tex = math_tex(node) or escape_markdown_text(node.get_text(" ", strip=True), in_code=in_code)
        if in_code:
            return tex
        return f"${tex}$"

    semantic_style = extract_semantic_style(node)
    if semantic_style and not in_code:
        content = render_inline_contents(node, context, in_code=False)
        if content:
            return f'<span style="{semantic_style}">{_apply_html_emphasis(content, node, classes)}</span>'
        return ""

    if node.name == "a":
        raw_href = normalize_href(node.get("href", ""), context)
        if raw_href.startswith(("http://", "https://")):
            return raw_href
        label = render_inline_contents(node, context, in_code=in_code)
        href = remap_panel_href(label, raw_href, context)
        if href.startswith(("http://", "https://")):
            return href
        return format_link(label, href, context)

    if node.name == "cite":
        return render_inline_contents(node, context, in_code=in_code)

    if node.name == "span" and "ltx_missing_citation" in classes and not in_code:
        key = re.sub(r"\s+", "", node.get_text(" ", strip=True))
        return context.citation_key_links.get(key, key)

    if node.name == "span" and "ltx_note" in classes:
        footnote_id, _ = _extract_footnote(node, context)
        return f"[^{footnote_id}]"

    if node.name == "sup":
        return render_inline_contents(node, context, in_code=in_code)

    if in_code and node.name in {"span", "em", "strong"}:
        return render_inline_contents(node, context, in_code=True)

    if node.name in {"em", "i"} or "ltx_font_italic" in classes:
        content = render_inline_contents(node, context, in_code=in_code)
        return f"*{content}*" if content else ""

    if node.name in {"strong", "b"} or "ltx_font_bold" in classes:
        content = render_inline_contents(node, context, in_code=in_code)
        return f"**{content}**" if content else ""

    if node.name == "u" or {"ltx_framed_underline", "ltx_font_underline"}.intersection(classes):
        content = render_inline_contents(node, context, in_code=in_code)
        return f"<u>{content}</u>" if content else ""

    if "ltx_font_typewriter" in classes and not in_code:
        return _render_typewriter_span(node, context)

    if node.name == "br":
        return "\n"

    return render_inline_contents(node, context, in_code=in_code)


def _extract_footnote(node: Tag, context: RenderContext) -> tuple[str, str]:
    note_content = node.select_one(".ltx_note_content")
    if note_content is None:
        note_id = str(len(context.footnote_order) + 1)
        return note_id, ""

    note_id = ""
    tag_node = note_content.select_one(".ltx_tag_note")
    if tag_node is not None:
        note_id = re.sub(r"\D+", "", tag_node.get_text(" ", strip=True))
    if not note_id:
        note_id = str(len(context.footnote_order) + 1)

    content_parts: list[str] = []
    for child in note_content.children:
        if isinstance(child, Tag) and "ltx_note_mark" in child.get("class", []):
            continue
        if isinstance(child, Tag) and "ltx_tag_note" in child.get("class", []):
            continue
        content_parts.append(_render_inline_node(child, context, in_code=False))
    footnote_text = _join_inline_parts(content_parts).strip()

    if note_id not in context.footnotes:
        context.footnotes[note_id] = footnote_text
        context.footnote_order.append(note_id)
    return note_id, footnote_text


def _render_typewriter_span(node: Tag, context: RenderContext) -> str:
    content_parts: list[str] = []
    footnote_refs: list[str] = []
    for child in node.children:
        if isinstance(child, Tag) and "ltx_note" in child.get("class", []):
            footnote_id, _ = _extract_footnote(child, context)
            footnote_refs.append(f"[^{footnote_id}]")
            continue
        content_parts.append(_render_inline_node(child, context, in_code=True))
    content = "".join(content_parts).strip()
    code = f"`{content}`" if content else ""
    return code + "".join(footnote_refs)


def _normalize_object_reference_label(*, label: str, href: str, context: RenderContext) -> str:
    if not href.startswith("#"):
        return label
    anchor = href[1:]
    semantic = context.semantic_anchor_map.get(anchor) or context.canonical_ids.get(anchor) or anchor
    if semantic.startswith("alg-"):
        if re.fullmatch(r"\d+(?:\.\d+)+", label.strip()):
            return semantic.split("-", 1)[1]
    return label


def _apply_html_emphasis(content: str, node: Tag, classes: set[str]) -> str:
    if not content:
        return content

    if "ltx_font_typewriter" in classes:
        content = f"<code>{content}</code>"
    if node.name == "u" or {"ltx_framed_underline", "ltx_font_underline"}.intersection(classes):
        content = f"<u>{content}</u>"
    if node.name in {"strong", "b"} or "ltx_font_bold" in classes:
        content = f"<strong>{content}</strong>"
    if node.name in {"em", "i"} or "ltx_font_italic" in classes:
        content = f"<em>{content}</em>"
    return content


def _normalize_listing_indent(text: str) -> str:
    text = text.replace("\t", "    ")
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    text = re.sub(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]", " ", text)
    count = len(text)
    if count <= 1:
        return " "
    return " " * min(count, 8)


def _collect_panel_ref_indices(children: list[object], context: RenderContext) -> dict[str, list[int]]:
    refs: dict[str, list[int]] = {}
    for index, child in enumerate(children):
        if not isinstance(child, Tag) or child.name != "a":
            continue
        href = normalize_href(child.get("href", ""), context)
        if not href.startswith("#"):
            continue
        parent = href[1:]
        if parent in context.panel_children:
            refs.setdefault(parent, []).append(index)
    return refs


def _resolve_panel_reference(
    label: str,
    href: str,
    context: RenderContext,
    *,
    container: Tag,
    sibling_nodes: list[object],
    index: int,
    panel_ref_indices: dict[str, list[int]],
    panel_ref_counts: dict[str, int],
) -> tuple[str, str]:
    if not href.startswith("#"):
        return label, href
    parent = href[1:]
    children = context.panel_children.get(parent)
    if not children:
        return label, remap_panel_href(label, href, context)
    indices = panel_ref_indices.get(parent, [])

    source_resolution = _resolve_panel_reference_from_source(
        label,
        href,
        context,
        container=container,
        panel_ref_counts=panel_ref_counts,
        expected_ref_count=max(1, len(indices)),
    )
    if source_resolution is not None:
        return source_resolution

    object_needs = context.object_needs
    if object_needs is not None:
        strict_for_parent = bool(context.source_evidence) and object_needs.needs_strict_panel_rewrite_for(parent)
    else:
        strict_for_parent = context.strict_panel_reference_rewrite and (
            not context.strict_panel_parent_ids or parent in context.strict_panel_parent_ids
        )
    if strict_for_parent:
        return label, href

    direct = remap_panel_href(label, href, context)
    if len(indices) > 1:
        current_count = panel_ref_counts.get(parent, 0)
        panel_ref_counts[parent] = current_count + 1
        labels = [_extract_label_from_node(sibling_nodes[i], context) for i in indices]
        unique_labels = {value for value in labels if value}
        if len(indices) <= len(children) and len(unique_labels) <= 1:
            child_label, child_id, _ = children[current_count]
            return _rewrite_reference_label(label, child_label), f"#{child_id}"

    suffix = _peek_following_text(sibling_nodes, index)
    panel_from_suffix = _panel_index_from_suffix(suffix, len(children))
    if direct == href and panel_from_suffix is not None:
        child_label, child_id, _ = children[panel_from_suffix]
        return _rewrite_reference_label(label, child_label), f"#{child_id}"

    container_text = container.get_text(" ", strip=True)
    best, best_score = _best_panel_child_by_caption_similarity(container_text, children)
    if best is not None:
        if direct != href:
            direct_score = _panel_child_similarity_score(container_text, direct[1:], children)
            if best_score > direct_score:
                for child_label, child_id, _ in children:
                    if child_id == best:
                        return _rewrite_reference_label(label, child_label), f"#{best}"
        if direct == href:
            for child_label, child_id, _ in children:
                if child_id == best:
                    return _rewrite_reference_label(label, child_label), f"#{best}"
    if direct != href:
        for child_label, child_id, _ in children:
            if f"#{child_id}" == direct:
                return _rewrite_reference_label(label, child_label), direct
        return label, direct
    return label, href


def _peek_following_text(sibling_nodes: list[object], index: int) -> str:
    for sibling in sibling_nodes[index + 1 :]:
        if isinstance(sibling, NavigableString):
            text = str(sibling).strip()
            if text:
                return text
        elif isinstance(sibling, Tag):
            text = sibling.get_text(" ", strip=True)
            if text:
                return text
    return ""


def _panel_index_from_suffix(text: str, count: int) -> int | None:
    match = re.match(r"^\(([a-zA-Z])\)", text.strip())
    if not match:
        return None
    offset = ord(match.group(1).lower()) - ord("a")
    if 0 <= offset < count:
        return offset
    return None


def _extract_label_from_node(node: object, context: RenderContext) -> str:
    if not isinstance(node, Tag) or node.name != "a":
        return ""
    return render_inline_contents(node, context, in_code=False)


def _best_panel_child_by_caption_similarity(
    container_text: str, children: list[tuple[str, str, str]]
) -> tuple[str | None, int]:
    source_tokens = _meaningful_tokens(container_text)
    if not source_tokens:
        return None, 0
    best_score = 0
    best_child: str | None = None
    for _label, child_id, caption_text in children:
        score = len(source_tokens & _meaningful_tokens(caption_text))
        if score > best_score:
            best_score = score
            best_child = child_id
    return best_child, best_score


def _panel_child_similarity_score(
    container_text: str, child_id: str, children: list[tuple[str, str, str]]
) -> int:
    source_tokens = _meaningful_tokens(container_text)
    for _label, current_id, caption_text in children:
        if current_id == child_id:
            return len(source_tokens & _meaningful_tokens(caption_text))
    return 0


def _meaningful_tokens(text: str) -> set[str]:
    tokens = {token.lower() for token in re.findall(r"[A-Za-z]{3,}", text)}
    return tokens - {"figure", "table", "with", "without", "and", "the", "for", "that", "this"}


def _rewrite_reference_label(label: str, new_label: str) -> str:
    stripped = label.strip()
    if re.fullmatch(r"[0-9A-Za-z.]+", stripped):
        return new_label
    return re.sub(r"([0-9A-Za-z.]+)(?!.*[0-9A-Za-z.])", new_label, label)


def _resolve_panel_reference_from_source(
    label: str,
    href: str,
    context: RenderContext,
    *,
    container: Tag,
    panel_ref_counts: dict[str, int],
    expected_ref_count: int,
) -> tuple[str, str] | None:
    evidence = context.source_evidence
    if evidence is None or not href.startswith("#"):
        return None

    parent = href[1:]
    children = context.panel_children.get(parent)
    if not children:
        return None

    panel_group = evidence.best_panel_group_for(children, kind=_panel_kind(children))
    if panel_group is None:
        return None

    label_to_child = evidence.panel_label_to_child_map(children, panel_group)
    if not label_to_child:
        return None

    direct = _direct_source_child_match(label, label_to_child)
    if direct is not None and expected_ref_count == 1:
        return direct

    paragraph = evidence.best_reference_paragraph(
        container.get_text(" ", strip=True),
        candidate_refs=set(label_to_child),
        expected_ref_count=expected_ref_count,
    )
    if paragraph is None:
        return None

    source_children = [label_to_child[ref] for ref in paragraph.refs if ref in label_to_child]
    if not source_children:
        return None

    index = panel_ref_counts.get(parent, 0)
    if index >= len(source_children):
        return None
    panel_ref_counts[parent] = index + 1

    child_label, child_id = source_children[index]
    return _rewrite_reference_label(label, child_label), f"#{child_id}"


def _panel_kind(children: list[tuple[str, str, str]]) -> str | None:
    sample_caption = children[0][2]
    if sample_caption.startswith("Figure"):
        return "fig"
    if sample_caption.startswith("Table"):
        return "tbl"
    if sample_caption.startswith("Algorithm"):
        return "alg"
    return None

def _direct_source_child_match(
    label: str,
    label_to_child: dict[str, tuple[str, str]],
) -> tuple[str, str] | None:
    stripped = label.strip()
    if not stripped:
        return None
    for source_label, (child_label, child_id) in label_to_child.items():
        if stripped == child_label or stripped == source_label:
            return _rewrite_reference_label(label, child_label), f"#{child_id}"
    return None
