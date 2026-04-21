from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="atlas_forge",
        description="Fetch official arXiv HTML and write a fidelity-first raw bundle.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest = subparsers.add_parser("ingest")
    ingest.add_argument("input", nargs="+")
    ingest.add_argument("--config", default="")
    ingest.add_argument("--output-root", default="")
    ingest.add_argument("--work-root", default="")
    ingest.add_argument("--obsidian-root", default="")
    ingest.add_argument("--obsidian-raw-root", default="")
    ingest.add_argument("--obsidian-publish", dest="obsidian_publish", action="store_true", default=None)
    ingest.add_argument("--no-obsidian-publish", dest="obsidian_publish", action="store_false")
    return parser
