from __future__ import annotations

import re

from bs4.element import Tag


UNICODE_SPACE_RE = re.compile(r"[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")


def escape_markdown_text(text: str, *, in_code: bool = False) -> str:
    text = text.replace("\xa0", " ")
    if in_code:
        return text
    text = text.replace("\\", "\\\\")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    text = text.replace("*", "\\*")
    text = text.replace("_", "\\_")
    text = text.replace("[", "\\[")
    text = text.replace("]", "\\]")
    return text


def squash_blank_lines(lines: list[str]) -> str:
    output: list[str] = []
    previous_blank = False
    for line in lines:
        is_blank = line == ""
        if is_blank and previous_blank:
            continue
        output.append(line)
        previous_blank = is_blank
    return "\n".join(output).strip() + "\n"


def normalize_listing_whitespace(text: str) -> str:
    text = ZERO_WIDTH_RE.sub("", text)
    text = UNICODE_SPACE_RE.sub(" ", text)
    text = text.replace("\r", "")
    text = re.sub(r"[ \t]*\n[ \t]*", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"(\()\s+", r"\1", text)
    text = re.sub(r"\s+(\))", r"\1", text)
    text = re.sub(r"\s+\]", "]", text)
    text = re.sub(r"\[\s+", "[", text)
    return text.strip()


def extract_semantic_style(node: Tag) -> str:
    style = node.get("style", "").strip()
    if not style:
        return ""

    fg_match = re.search(r"--ltx-fg-color:\s*(#[0-9A-Fa-f]{6})", style)
    bg_match = re.search(r"--ltx-bg-color:\s*(#[0-9A-Fa-f]{6})", style)
    styles: list[str] = []
    if fg_match:
        styles.append(f"color: {fg_match.group(1)};")
    if bg_match:
        styles.append(f"background-color: {bg_match.group(1)};")
    return " ".join(styles)


def cleanup_markdown_output(markdown: str) -> str:
    markdown = re.sub(r"\[Link\]\((https?://[^)]+)\)", r"\1", markdown)
    markdown = re.sub(r"\[(https?://[^]]+)\]\(\1\)", r"\1", markdown)
    markdown = re.sub(r"External Links:\s*(?:\d{4}\.\d{4,5},\s*)?(https?://\S+)", r"\1", markdown)
    markdown = re.sub(r"External Links:\s*", "", markdown)
    markdown = re.sub(r"<(https?://[^>\s]+)>", r"\1", markdown)
    return markdown


def strip_outer_markdown_emphasis(text: str) -> str:
    if text.startswith("**") and text.endswith("**") and len(text) >= 4:
        return text[2:-2]
    return text


def wrap_fenced_block(lines: list[str], *, info: str = "") -> list[str]:
    max_run = 0
    for line in lines:
        for match in re.finditer(r"`+", line):
            max_run = max(max_run, len(match.group(0)))
    fence = "`" * max(3, max_run + 1)
    opener = f"{fence}{info}" if info else fence
    return [opener, *lines, fence, ""]
