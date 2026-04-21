from __future__ import annotations

import re

from bs4.element import Tag


def math_tex(math_node: Tag) -> str:
    annotation = math_node.find("annotation", attrs={"encoding": "application/x-tex"})
    if annotation is None:
        return ""
    return _sanitize_math_tex(annotation.get_text("", strip=True))


def strip_leading_displaystyle(tex: str) -> str:
    return re.sub(r"^\\displaystyle\s*", "", tex).strip()


def tag_from_equation_label(label: str) -> str:
    cleaned = label.strip()
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = cleaned[1:-1].strip()
    return f"\\tag{{{cleaned}}}"


def _sanitize_math_tex(tex: str) -> str:
    tex = tex.strip()
    tex = re.sub(r"\\footnotesize\s*", "", tex)
    tex = re.sub(r"\\textsc\{([^{}]+)\}\{\}", r"\\text{\1}", tex)
    tex = re.sub(r"\\textsc\{([^{}]+)\}", r"\\text{\1}", tex)
    return tex.strip()
