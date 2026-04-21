from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RenderContext:
    footnotes: dict[str, str] = field(default_factory=dict)
    footnote_order: list[str] = field(default_factory=list)
    citation_key_links: dict[str, str] = field(default_factory=dict)
    canonical_ids: dict[str, str] = field(default_factory=dict)
    panel_reference_map: dict[tuple[str, str], str] = field(default_factory=dict)
    panel_children: dict[str, list[tuple[str, str, str]]] = field(default_factory=dict)
    semantic_anchor_map: dict[str, str] = field(default_factory=dict)
    source_evidence: Any = None
    strict_panel_reference_rewrite: bool = False
    strict_panel_parent_ids: set[str] = field(default_factory=set)
    object_needs: Any = None
