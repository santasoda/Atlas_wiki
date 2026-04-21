from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup


@dataclass(slots=True)
class ObjectNeeds:
    source_required: bool = False
    reasons: list[str] = field(default_factory=list)
    strict_panel_rewrite: bool = False
    panel_parent_ids: list[str] = field(default_factory=list)
    pseudo_table_ids: list[str] = field(default_factory=list)
    foreignobject_figure_ids: list[str] = field(default_factory=list)
    algorithm_object_present: bool = False

    def source_reason(self) -> str:
        return ",".join(self.reasons)

    def needs_strict_panel_rewrite_for(self, parent_id: str) -> bool:
        return self.strict_panel_rewrite and (
            not self.panel_parent_ids or parent_id in self.panel_parent_ids
        )

    def needs_source_for_table(self, object_id: str) -> bool:
        return object_id in self.pseudo_table_ids

    def needs_source_for_figure_text(self, object_id: str) -> bool:
        return object_id in self.foreignobject_figure_ids

    def to_trace_dict(self) -> dict[str, object]:
        return {
            "reasons": self.reasons,
            "strict_panel_rewrite": self.strict_panel_rewrite,
            "panel_parent_ids": self.panel_parent_ids,
            "pseudo_table_ids": self.pseudo_table_ids,
            "foreignobject_figure_ids": self.foreignobject_figure_ids,
            "algorithm_object_present": self.algorithm_object_present,
        }


def write_object_needs_json(object_needs: ObjectNeeds, output_path: str | Path) -> Path:
    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(object_needs.to_trace_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def analyze_object_needs(html: str) -> ObjectNeeds:
    soup = BeautifulSoup(html, "html.parser")
    needs = ObjectNeeds()

    panel_parent_ids = [
        str(parent.get("id", "")).strip()
        for parent in soup.find_all("figure")
        if parent.get("id")
        and len(
            [
                child
                for child in parent.find_all("figure")
                if child is not parent and "ltx_figure_panel" in child.get("class", [])
            ]
        )
        >= 2
    ]
    if panel_parent_ids:
        parent_ref_patterns = {f"#{parent_id}" for parent_id in panel_parent_ids}
        has_parent_reference = any(
            isinstance(link.get("href"), str) and link.get("href", "").strip() in parent_ref_patterns
            for link in soup.find_all("a", href=True)
        )
        if has_parent_reference:
            needs.reasons.append("panel-parent-reference")
            needs.strict_panel_rewrite = True
            needs.panel_parent_ids = panel_parent_ids

    if soup.find("figure", class_="ltx_float_algorithm") is not None or soup.find(class_="ltx_listing") is not None:
        needs.reasons.append("algorithm-object")
        needs.algorithm_object_present = True

    pseudo_table_ids = [
        str(figure.get("id", "")).strip()
        for figure in soup.find_all("figure")
        if figure.get("class") and "ltx_table" in figure.get("class", []) and figure.find("table") is None and figure.get("id")
    ]
    if pseudo_table_ids:
        needs.reasons.append("pseudo-table")
        needs.pseudo_table_ids = pseudo_table_ids

    foreignobject_figure_ids = [
        str(figure.get("id", "")).strip()
        for figure in soup.find_all("figure")
        if (figure.find("foreignObject") is not None or figure.find("foreignobject") is not None) and figure.get("id")
    ]
    if foreignobject_figure_ids:
        needs.reasons.append("foreignobject-figure")
        needs.foreignobject_figure_ids = foreignobject_figure_ids

    needs.source_required = bool(needs.reasons)
    return needs
