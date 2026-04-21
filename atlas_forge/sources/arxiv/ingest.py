from __future__ import annotations

import json
from pathlib import Path

from ...bundle import create_raw_bundle
from ...publish import publish_bundle
from ...publish.raw_index import build_raw_index, refresh_raw_index
from ...publish.relation_index import rebuild_relation_index, update_relation_index
from ...publish.reference_rewrite import rewrite_published_notes_from_source_references
from ...runtime import load_app_config, resolve_configured_path
from ...runtime.cleanup import cleanup_failed_job, cleanup_job_root
from .draft import build_arxiv_bundle_draft
from .fetch import fetch_html_input
from .parse import build_parser
from .reference_resolver import merge_resolution_into_source_catalog, resolve_source_references_against_raw_index
from .source_fallback import read_source_reference_catalog_json, write_source_reference_catalog_json


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    app_config = load_app_config(args.config or None)
    config_base_dir = Path(args.config).expanduser().resolve().parent if args.config else Path.cwd()
    output_root = resolve_configured_path(args.output_root or app_config.bundle_root, base_dir=config_base_dir)
    work_root = resolve_configured_path(args.work_root or app_config.work_root, base_dir=config_base_dir)
    obsidian_publish = app_config.obsidian.enabled if args.obsidian_publish is None else args.obsidian_publish
    obsidian_root = (
        resolve_configured_path(args.obsidian_root or app_config.obsidian.vault_root, base_dir=config_base_dir)
        if (args.obsidian_root or app_config.obsidian.vault_root)
        else None
    )
    obsidian_raw_root = args.obsidian_raw_root or app_config.obsidian.raw_root

    successes: list[Path] = []
    failures: list[tuple[str, Exception]] = []

    for index, input_value in enumerate(args.input, start=1):
        if len(args.input) == 1:
            job_root = work_root.resolve()
        else:
            job_root = (work_root / "jobs" / f"job-{index:03d}").resolve()

        bundle_dir: Path | None = None
        published_dir: Path | None = None
        try:
            fetch_result = fetch_html_input(input_value, job_root)
            bundle_draft = build_arxiv_bundle_draft(fetch_result)
            bundle_dir = create_raw_bundle(output_root=output_root, bundle_draft=bundle_draft)
            if obsidian_publish:
                if obsidian_root is None:
                    raise ValueError("Obsidian publish is enabled but no obsidian vault root is configured")
                published_dir = publish_bundle(
                    bundle_dir=bundle_dir,
                    vault_root=obsidian_root,
                    raw_root=obsidian_raw_root,
                )
                _maybe_write_reference_resolution_report(
                    bundle_dir=bundle_dir,
                    vault_root=obsidian_root,
                    raw_root=obsidian_raw_root,
                    published_dir=published_dir,
                )
            cleanup_job_root(job_root)
            successes.append(bundle_dir)
        except Exception as exc:
            cleanup_failed_job(job_root, bundle_dir, published_dir)
            failures.append((input_value, exc))

    for bundle_dir in successes:
        print(str(bundle_dir))

    if failures:
        if len(failures) == 1:
            raise failures[0][1]
        failure_messages = "; ".join(f"{input_value}: {exc}" for input_value, exc in failures)
        raise RuntimeError(f"One or more arXiv ingest jobs failed: {failure_messages}")
    return 0


def _maybe_write_reference_resolution_report(*, bundle_dir: Path, vault_root: Path, raw_root: str, published_dir: Path | None = None) -> None:
    source_catalog_path = bundle_dir / "source" / ".atlas_forge" / "source-references.json"
    if not source_catalog_path.exists():
        return
    source_catalog = read_source_reference_catalog_json(source_catalog_path)
    raw_index_path = refresh_raw_index(vault_root=vault_root, raw_root=raw_root)
    raw_index = build_raw_index(vault_root=vault_root, raw_root=raw_root)
    manifest = json.loads((bundle_dir / "manifest.json").read_text(encoding="utf-8"))
    source_canonical_id = str(manifest.get("canonical_id") or "")
    source_index_entry = next((entry for entry in raw_index if entry.canonical_id == source_canonical_id), None)
    report = resolve_source_references_against_raw_index(
        source_catalog=source_catalog,
        raw_index=raw_index,
    )
    merged_catalog = merge_resolution_into_source_catalog(
        source_catalog=source_catalog,
        report=report,
    )
    write_source_reference_catalog_json(
        merged_catalog,
        source_catalog_path,
    )
    if published_dir is not None:
        published_atlas_dir = published_dir / ".atlas_forge"
        published_atlas_dir.mkdir(parents=True, exist_ok=True)
        write_source_reference_catalog_json(
            merged_catalog,
            published_atlas_dir / "source-references.json",
        )
    update_relation_index(
        index_path=raw_index_path.parent / "relation-index.json",
        source_canonical_id=source_canonical_id,
        source_note_path=source_index_entry.note_path if source_index_entry is not None else "",
        source_kind=source_index_entry.kind if source_index_entry is not None else "unknown",
        source_title=source_index_entry.title if source_index_entry is not None else "",
        resolution_report=report,
    )
    if published_dir is not None:
        rewrite_published_notes_from_source_references(
            published_dir=published_dir,
            vault_root=vault_root,
            source_catalog=merged_catalog,
        )
        _backfill_published_reference_resolutions(
            vault_root=vault_root,
            raw_root=raw_root,
        )
    resolution_report_path = bundle_dir / "source" / ".atlas_forge" / "reference-resolution-report.json"
    if resolution_report_path.exists():
        resolution_report_path.unlink()


def _backfill_published_reference_resolutions(*, vault_root: Path, raw_root: str) -> None:
    raw_index_path = refresh_raw_index(vault_root=vault_root, raw_root=raw_root)
    raw_index = build_raw_index(vault_root=vault_root, raw_root=raw_root)
    raw_entries = [entry.to_trace_dict() for entry in raw_index]
    by_canonical_id = {entry.canonical_id: entry for entry in raw_index if entry.canonical_id}
    resolutions: list[tuple[str, str, str, str, object]] = []

    for raw_entry in raw_index:
        note_dir = (vault_root / raw_entry.note_path).parent
        source_catalog_path = note_dir / ".atlas_forge" / "source-references.json"
        if not source_catalog_path.exists():
            continue
        source_catalog = read_source_reference_catalog_json(source_catalog_path)
        report = resolve_source_references_against_raw_index(
            source_catalog=source_catalog,
            raw_index=raw_index,
        )
        merged_catalog = merge_resolution_into_source_catalog(
            source_catalog=source_catalog,
            report=report,
        )
        write_source_reference_catalog_json(
            merged_catalog,
            source_catalog_path,
        )
        rewrite_published_notes_from_source_references(
            published_dir=note_dir,
            vault_root=vault_root,
            source_catalog=merged_catalog,
        )
        current_entry = by_canonical_id.get(raw_entry.canonical_id)
        if current_entry is None:
            continue
        resolutions.append(
            (
                current_entry.canonical_id,
                current_entry.note_path,
                current_entry.kind,
                current_entry.title,
                report,
            )
        )

    rebuild_relation_index(
        index_path=raw_index_path.parent / "relation-index.json",
        raw_entries=raw_entries,
        resolutions=resolutions,
    )
