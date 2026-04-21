# Atlas Forge

## Local setup

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/pip install -U beautifulsoup4
cp atlas_forge.local.example.yaml atlas_forge.local.yaml
```

Current source support:

1. `arXiv`
2. local HTML

Portable committed defaults come from `atlas_forge.yaml`:

- local raw bundles: `data/bundles`
- local temporary work: `data/work`
- Obsidian publish: disabled until you provide a local config via `--config`

For normal cross-machine development, keep machine-specific paths in an untracked local config such as `atlas_forge.local.yaml`, then run with `--config atlas_forge.local.yaml`.

Example local config:

```yaml
paths:
  bundle_root: data/bundles
  work_root: data/work
obsidian:
  enabled: true
  vault_root: /path/to/your/ObsidianVault
  raw_root: Atlas/raw/papers
```

The Obsidian publish step materializes a minimal published raw view into the configured vault rather than copying the whole local bundle. `vault_root` must point at a real Obsidian vault that already contains `.obsidian/`.

Ingest:

```bash
.venv/bin/python -m atlas_forge ingest 1810.04805 --config atlas_forge.local.yaml
.venv/bin/python -m atlas_forge ingest https://arxiv.org/abs/1810.04805 --config atlas_forge.local.yaml
.venv/bin/python -m atlas_forge ingest /path/to/original.html --config atlas_forge.local.yaml
```

`ingest` writes a fidelity-first local bundle containing:

- `raw.md`
- `assets/`
- `source/original.html`
- `source/original.pdf` for fetched arXiv inputs
- `source/fetch.json` as a thin fetch-layer record
- `source/.atlas_forge/object-needs.json` when downstream recovery logic is activated
- `source/.atlas_forge/source-references.json` for arXiv source-native bibliography identity
- `source/.atlas_forge/source-evidence.json` when source fallback is activated
- `manifest.json`

`raw.md` keeps only high-value navigation signals:

- section / appendix headings
- figures, tables, equations, algorithms
- bibliography entries and footnotes

It intentionally avoids paragraph-level anchor noise, and uses standard Markdown links for internal references.

Rendering strategy is intentionally mixed by object type:

- document text remains HTML-first
- algorithms are source-first when source evidence is available
- template-like figures with embedded text can be source-first
- pseudo / broken tables can be source-first
- native complex HTML tables currently stay HTML-first unless the HTML structure is clearly broken
- panel child references are only rewritten when source evidence can justify the child target; otherwise the parent reference is preserved

This keeps `raw.md` renderable in Obsidian while still using LaTeX/source as the truth source for objects whose HTML projection is unreliable.

Published Obsidian raw notes are materialized separately under `Atlas/raw/papers/<short_slug>--<version_id>/` and currently contain:

- `<short_slug>--<version_id>.md`
- `<short_slug>.appendix.md` when the paper has appendix content
- `<short_slug>.references.md` when bibliography entries exist
- `<short_slug>--<version_id>.pdf` when arXiv does not expose an HTML article page and we publish an abs/PDF fallback
- `assets/`
- `.atlas_forge/source-references.json` when arXiv source-native bibliography identity is available

The published view does not copy `source/`, `manifest.json`, or debug `.atlas_forge/` sidecars into the vault. The per-paper published machine sidecar is `source-references.json`, which is kept for later cross-paper alignment.

The vault root also maintains corpus-level machine indexes under `Atlas/raw/.atlas_forge/`:

- `raw-index.json`
- `relation-index.json`

Debug-only overrides:

```bash
.venv/bin/python -m atlas_forge ingest 1810.04805 --config atlas_forge.local.yaml
.venv/bin/python -m atlas_forge ingest 1810.04805 --config atlas_forge.local.yaml --obsidian-root /some/other/vault
.venv/bin/python -m atlas_forge ingest 1810.04805 --no-obsidian-publish
```

`--config` is the normal cross-machine continuation contract. Path flags such as `--obsidian-root` are still available for ad hoc debugging, but they are not the primary workflow documented for a fresh machine.

Batch behavior:

- single input keeps the classic `data/work` layout
- multiple inputs use isolated job directories under `data/work/jobs/job-*`
- if one job fails, its own work/bundle/publish outputs are cleaned; other jobs can still finish
