from __future__ import annotations

import sys

from .sources.arxiv import ingest as _arxiv_ingest


def build_parser():
    return _arxiv_ingest.build_parser()


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    return _arxiv_ingest.main(argv)


__all__ = ["build_parser", "main"]
