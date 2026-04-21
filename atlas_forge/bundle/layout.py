from __future__ import annotations

import hashlib
import re
from pathlib import Path


def slugify(text: str, max_length: int = 80) -> str:
    text = text.lower()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "-", text).strip("-")
    return text[:max_length] or "item"


def build_bundle_name(*, title: str, source_key: str) -> str:
    return f"{slugify(title)}--{source_key}"


def build_html_source_key(html_path: str | Path) -> str:
    source_path = Path(html_path).expanduser().resolve()
    stem = slugify(source_path.stem)
    if stem and stem != "original":
        return stem
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()[:16]
    return digest
