from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PackageLayoutTests(unittest.TestCase):
    def test_main_package_is_atlas_forge(self) -> None:
        self.assertTrue((ROOT / "atlas_forge").is_dir())
        self.assertFalse((ROOT / "paperreader").exists())

    def test_required_subpackages_exist(self) -> None:
        required = [
            ROOT / "atlas_forge" / "sources" / "arxiv",
            ROOT / "atlas_forge" / "bundle",
            ROOT / "atlas_forge" / "publish",
            ROOT / "atlas_forge" / "runtime",
        ]
        for path in required:
            self.assertTrue(path.is_dir(), path)

    def test_module_entrypoint_imports(self) -> None:
        spec = importlib.util.find_spec("atlas_forge")
        self.assertIsNotNone(spec)

    def test_bundle_writer_stays_source_agnostic(self) -> None:
        text = (ROOT / "atlas_forge" / "bundle" / "write.py").read_text(encoding="utf-8")
        self.assertNotIn("HtmlFetchResult", text)
        self.assertNotIn("sources.arxiv", text)

    def test_no_mainline_paperreader_references_remain_in_primary_docs(self) -> None:
        tracked = [
            ROOT / "README.md",
            ROOT / "AGENT.md",
            ROOT / "atlas_forge.yaml",
        ]
        for path in tracked:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("paperreader ingest", text)
            self.assertNotIn("paper.md", text)
