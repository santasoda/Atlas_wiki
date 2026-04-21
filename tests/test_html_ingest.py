from __future__ import annotations

import sys
import tempfile
import unittest
import urllib.error
from contextlib import ExitStack
from pathlib import Path
from textwrap import dedent
from unittest.mock import patch

from atlas_forge.bundle import BundleDraft, create_raw_bundle
from atlas_forge.bundle.draft import BundleFile
from atlas_forge.cli import main
from atlas_forge.publish import publish_bundle
from atlas_forge.publish.raw_index import build_raw_index
from atlas_forge.runtime import AppConfig, load_app_config
from atlas_forge.sources.arxiv.assets import plan_localized_image_assets
from atlas_forge.sources.arxiv import HtmlFetchResult, convert_arxiv_html_to_raw_markdown
from atlas_forge.sources.arxiv import draft as arxiv_draft
from atlas_forge.sources.arxiv import fetch as arxiv_fetch
from atlas_forge.sources.arxiv import ingest as arxiv_ingest
from atlas_forge.sources.arxiv.object_needs import ObjectNeeds, analyze_object_needs
from atlas_forge.sources.arxiv.source_fallback import (
    SourceAppendixSection,
    SourceEvidence,
    SourceAlgorithm,
    SourceFigureTextBlock,
    SourceBibliographyEntry,
    SourceObject,
    SourcePanelGroup,
    SourceReferenceCatalog,
    SourceReferenceParagraph,
    SourceTable,
    SourceTableCell,
    SourceTableRow,
)


def _run_local_ingest(html_path: Path, output_root: Path, work_root: Path) -> Path:
    with patch("builtins.print") as print_mock:
        exit_code = main(
            [
                "ingest",
                str(html_path),
                "--output-root",
                str(output_root),
                "--work-root",
                str(work_root),
                "--no-obsidian-publish",
            ]
        )
    assert exit_code == 0
    print_mock.assert_called_once()
    return Path(print_mock.call_args.args[0])


class HtmlIngestTests(unittest.TestCase):
    def test_fetch_arxiv_html_falls_back_to_abs_when_html_endpoint_missing(self) -> None:
        feed_xml = dedent(
            """\
            <feed xmlns="http://www.w3.org/2005/Atom">
              <entry>
                <id>http://arxiv.org/abs/2604.08377v1</id>
                <title>SkillClaw: Let Skills Evolve Collectively with Agentic Evolver</title>
                <published>2026-04-09T15:38:27Z</published>
                <summary>Abstract body.</summary>
                <author><name>Ada Lovelace</name></author>
                <link rel="alternate" type="text/html" href="https://arxiv.org/abs/2604.08377v1" />
              </entry>
            </feed>
            """
        ).encode("utf-8")

        def fake_download(url: str, *, attempts: int = 3, delay_seconds: float = 1.0) -> bytes:
            if "api/query" in url:
                return feed_xml
            if url == "https://arxiv.org/html/2604.08377v1":
                raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)
            if url == "https://ar5iv.labs.arxiv.org/html/2604.08377":
                raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)
            if url == "https://arxiv.org/abs/2604.08377v1":
                return b"<html><head><title>SkillClaw</title></head><body><h1>SkillClaw</h1></body></html>"
            if url == "https://arxiv.org/pdf/2604.08377v1.pdf":
                return b"%PDF-1.7"
            raise AssertionError(url)

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(arxiv_fetch, "_download_bytes", side_effect=fake_download):
                result = arxiv_fetch.fetch_arxiv_html("2604.08377", Path(tmpdir))
            self.assertEqual(result.input_type, "arxiv_abs")
            self.assertEqual(result.html_url, "https://arxiv.org/abs/2604.08377v1")
            self.assertEqual(Path(result.html_path).read_text(encoding="utf-8"), "<html><head><title>SkillClaw</title></head><body><h1>SkillClaw</h1></body></html>")
            self.assertEqual(Path(result.pdf_path).read_bytes(), b"%PDF-1.7")

    def test_fetch_arxiv_html_falls_back_to_ar5iv_before_abs(self) -> None:
        feed_xml = dedent(
            """\
            <feed xmlns="http://www.w3.org/2005/Atom">
              <entry>
                <id>http://arxiv.org/abs/2602.12670v3</id>
                <title>SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks</title>
                <published>2026-02-20T12:00:00Z</published>
                <summary>Abstract body.</summary>
                <author><name>Ada Lovelace</name></author>
                <link rel="alternate" type="text/html" href="https://arxiv.org/abs/2602.12670v3" />
              </entry>
            </feed>
            """
        ).encode("utf-8")

        def fake_download(url: str, *, attempts: int = 3, delay_seconds: float = 1.0) -> bytes:
            if "api/query" in url:
                return feed_xml
            if url == "https://arxiv.org/html/2602.12670v3":
                raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)
            if url == "https://ar5iv.labs.arxiv.org/html/2602.12670":
                return b"<html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>SkillsBench</h1></article></body></html>"
            if url == "https://arxiv.org/pdf/2602.12670v3.pdf":
                return b"%PDF-1.7"
            raise AssertionError(url)

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(arxiv_fetch, "_download_bytes", side_effect=fake_download):
                result = arxiv_fetch.fetch_arxiv_html("2602.12670", Path(tmpdir))
            self.assertEqual(result.input_type, "arxiv_html")
            self.assertEqual(result.html_url, "https://ar5iv.labs.arxiv.org/html/2602.12670")

    def test_fetch_local_html_prefers_companion_fetch_metadata_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><head><title>Fallback Title</title></head><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>Fallback Title</h1></article></body></html>",
                encoding="utf-8",
            )
            (root / "fetch.json").write_text(
                dedent(
                    """\
                    {
                      "input_type": "arxiv_html",
                      "title": "How Well",
                      "authors": ["Ada Lovelace"],
                      "year": 2026,
                      "venue": "arXiv",
                      "doi": "",
                      "arxiv_id": "2604.04323",
                      "arxiv_version": "2604.04323v1",
                      "abstract": "Abstract body.",
                      "source_url": "https://arxiv.org/abs/2604.04323v1",
                      "html_url": "https://arxiv.org/html/2604.04323v1",
                      "pdf_url": "https://arxiv.org/pdf/2604.04323v1.pdf",
                      "pdf_path": "/tmp/original.pdf"
                    }
                    """
                ),
                encoding="utf-8",
            )

            result = arxiv_fetch.fetch_local_html(html_path)

        self.assertEqual(result.input_type, "local_html")
        self.assertEqual(result.title, "How Well")
        self.assertEqual(result.arxiv_id, "2604.04323")
        self.assertEqual(result.arxiv_version, "2604.04323v1")
        self.assertEqual(result.source_url, "https://arxiv.org/abs/2604.04323v1")
        self.assertEqual(result.pdf_url, "https://arxiv.org/pdf/2604.04323v1.pdf")

    def test_fetch_arxiv_html_falls_back_to_abs_when_html_like_pages_lack_article_body(self) -> None:
        feed_xml = dedent(
            """\
            <feed xmlns="http://www.w3.org/2005/Atom">
              <entry>
                <id>http://arxiv.org/abs/2604.08377v1</id>
                <title>SkillClaw: Let Skills Evolve Collectively with Agentic Evolver</title>
                <published>2026-04-09T15:38:27Z</published>
                <summary>Abstract body.</summary>
                <author><name>Ada Lovelace</name></author>
                <link rel="alternate" type="text/html" href="https://arxiv.org/abs/2604.08377v1" />
              </entry>
            </feed>
            """
        ).encode("utf-8")

        def fake_download(url: str, *, attempts: int = 3, delay_seconds: float = 1.0) -> bytes:
            if "api/query" in url:
                return feed_xml
            if url == "https://arxiv.org/html/2604.08377v1":
                return b"<html><body>placeholder</body></html>"
            if url == "https://ar5iv.labs.arxiv.org/html/2604.08377":
                return b"<html><body>still not an article</body></html>"
            if url == "https://arxiv.org/abs/2604.08377v1":
                return b"<html><head><title>SkillClaw</title></head><body><h1>SkillClaw</h1></body></html>"
            if url == "https://arxiv.org/pdf/2604.08377v1.pdf":
                return b"%PDF-1.7"
            raise AssertionError(url)

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(arxiv_fetch, "_download_bytes", side_effect=fake_download):
                result = arxiv_fetch.fetch_arxiv_html("2604.08377", Path(tmpdir))
            self.assertEqual(result.input_type, "arxiv_abs")
            self.assertEqual(result.html_url, "https://arxiv.org/abs/2604.08377v1")
            self.assertIn("SkillClaw", Path(result.html_path).read_text(encoding="utf-8"))

    def test_default_work_root_moves_under_cache(self) -> None:
        self.assertEqual(AppConfig().work_root, "data/work")
        self.assertEqual(load_app_config().work_root, "data/work")
        self.assertEqual(AppConfig().obsidian.raw_root, "Atlas/raw/papers")

    def test_asset_localizer_skips_html_responses_and_tries_later_candidates(self) -> None:
        markdown = "![Skill Ontology](2603.04448v1/x4.png)\n"

        class _Resp:
            def __init__(self, payload: bytes, content_type: str) -> None:
                self._payload = payload
                self.headers = type("H", (), {"get_content_type": lambda self: content_type})()

            def read(self) -> bytes:
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        def fake_urlopen(url: str):
            if url == "https://arxiv.org/html/2603.04448v1/2603.04448v1/x4.png":
                raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)
            if url == "https://arxiv.org/abs/2603.04448v1/2603.04448v1/x4.png":
                return _Resp(b"<html>not an image</html>", "text/html")
            if url == "https://arxiv.org/html/2603.04448v1/x4.png":
                return _Resp(b"\x89PNG\r\n\x1a\n", "image/png")
            raise AssertionError(url)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text("<html></html>", encoding="utf-8")
            with patch("atlas_forge.sources.arxiv.assets.urllib.request.urlopen", side_effect=fake_urlopen):
                rewritten, assets = plan_localized_image_assets(
                    markdown,
                    html_path,
                    staging_dir=root / ".assets",
                    base_href="",
                    fallback_base_url="https://arxiv.org/html/2603.04448v1",
                )
            self.assertIn("assets/images/2603.04448v1__x4.png", rewritten)
            self.assertEqual(len(assets), 1)
            self.assertTrue(assets[0].source_path.exists())

    def test_missing_citation_keys_render_as_author_year_links_from_source_catalog(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Trace2Skill</h1>
              <section class="ltx_section" id="S1">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                <p class="ltx_p">Skills improve performance <cite class="ltx_cite ltx_citemacro_citep">(<span class="ltx_ref ltx_missing_citation ltx_ref_self">li2026skillsbenchbenchmarkingagentskills</span>; <span class="ltx_ref ltx_missing_citation ltx_ref_self">xia2026skillrlevolvingagentsrecursive</span>)</cite>.</p>
              </section>
              <section id="bib" class="ltx_bibliography">
                <h2 class="ltx_title ltx_title_bibliography">References</h2>
                <ul class="ltx_biblist"></ul>
              </section>
            </article>
            </body>
            </html>
            """
        )
        catalog = SourceReferenceCatalog(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            bibliography_entries=[
                SourceBibliographyEntry(
                    key="li2026skillsbenchbenchmarkingagentskills",
                    raw_text="SkillsBench raw",
                    title="SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks",
                    authors=["Li, Xiangyi"],
                    year=2026,
                ),
                SourceBibliographyEntry(
                    key="xia2026skillrlevolvingagentsrecursive",
                    raw_text="SkillRL raw",
                    title="SkillRL: Evolving Agents via Recursive Skill-Augmented Reinforcement Learning",
                    authors=["Xia, Peng"],
                    year=2026,
                ),
            ],
        )

        markdown = convert_arxiv_html_to_raw_markdown(html, source_reference_catalog=catalog)
        self.assertIn("Li, [2026](#^bib-1)", markdown)
        self.assertIn("Xia, [2026](#^bib-2)", markdown)

    def test_top_level_contact_email_is_omitted_from_rendered_article(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Trace2Skill</h1>
              <p class="ltx_p">zhoumengyu.zmy@alibaba-inc.com</p>
              <section class="ltx_section" id="S1">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                <p class="ltx_p">Body text.</p>
              </section>
            </article>
            </body>
            </html>
            """
        )
        markdown = convert_arxiv_html_to_raw_markdown(html)
        self.assertNotIn("zhoumengyu.zmy@alibaba-inc.com", markdown)
        self.assertIn("Body text.", markdown)

    def test_foreignobject_typewriter_block_renders_as_fenced_code(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">EvoSkill</h1>
              <div class="ltx_para ltx_noindent">
                <foreignObject>
                  <p class="ltx_p"><span class="ltx_font_typewriter">101</span><span class="ltx_font_typewriter">---</span></p>
                  <p class="ltx_p"><span class="ltx_font_typewriter">102</span><span class="ltx_font_typewriter">name:</span><span class="ltx_font_typewriter">economic-timeseries-analysis</span></p>
                  <p class="ltx_p"><span class="ltx_font_typewriter">103</span><span class="ltx_font_typewriter">description:</span><span class="ltx_font_typewriter">Streamlined workflow</span></p>
                  <p class="ltx_p"><span class="ltx_font_typewriter">104</span><span class="ltx_font_typewriter">python scripts/analyze.py</span></p>
                </foreignObject>
              </div>
            </article>
            </body>
            </html>
            """
        )
        markdown = convert_arxiv_html_to_raw_markdown(html)
        self.assertIn("```text", markdown)
        self.assertIn("name:", markdown)
        self.assertIn("economic-timeseries-analysis", markdown)
        self.assertNotIn("`name``:", markdown)

    def test_foreignobject_with_embedded_listing_prefers_listing_download(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Skill Usage</h1>
              <div class="ltx_para ltx_noindent">
                <foreignObject>
                  <span class="ltx_p"><span class="ltx_text ltx_font_bold">Finding-Skills Skill</span></span>
                </foreignObject>
                <foreignObject>
                  <span class="ltx_listing ltx_lstlisting ltx_listing">
                    <span class="ltx_listing_data"><a href="data:text/plain;base64,IyBGaW5kaW5nIFNraWxscwoKQmVzdCBmb3IgZXhhY3QgbWF0Y2hlcw==">⬇</a></span>
                    <span class="ltx_listingline"><span class="ltx_font_typewriter">Finding</span><span class="ltx_font_typewriter"> </span><span class="ltx_font_typewriter">Skills</span></span>
                  </span>
                </foreignObject>
              </div>
            </article>
            </body>
            </html>
            """
        )
        markdown = convert_arxiv_html_to_raw_markdown(html)
        self.assertIn("```text", markdown)
        self.assertIn("# Finding Skills", markdown)
        self.assertIn("Best for exact matches", markdown)

    def test_listing_prefers_embedded_plaintext_download(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">EvoSkill</h1>
              <figure class="ltx_float ltx_lstlisting">
                <div class="ltx_listing ltx_lstlisting">
                  <div class="ltx_listing_data"><a href="data:text/plain;base64,bmFtZTogZWNvbm9taWMtdGltZXNlcmllcy1hbmFseXNpcwojIyBXb3JrZmxvdw==">⬇</a></div>
                  <div class="ltx_listingline"><span class="ltx_tag ltx_tag_listingline">1</span><span class="ltx_font_typewriter">name</span><span class="ltx_font_typewriter">:</span><span class="ltx_font_typewriter">broken</span></div>
                </div>
              </figure>
            </article>
            </body>
            </html>
            """
        )
        markdown = convert_arxiv_html_to_raw_markdown(html)
        self.assertIn("```text", markdown)
        self.assertIn("name: economic-timeseries-analysis", markdown)
        self.assertIn("## Workflow", markdown)
        self.assertNotIn("name:broken", markdown)

    def test_listing_download_uses_longer_outer_fence_when_payload_contains_inner_fences(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">EvoSkill</h1>
              <figure class="ltx_float ltx_lstlisting">
                <div class="ltx_listing ltx_lstlisting">
                  <div class="ltx_listing_data"><a href="data:text/plain;base64,LS0tCm5hbWU6IGRlbW8KYGBganNvbgp7ImEiOjF9CmBgYA==">⬇</a></div>
                </div>
              </figure>
            </article>
            </body>
            </html>
            """
        )
        markdown = convert_arxiv_html_to_raw_markdown(html)
        self.assertIn("````text", markdown)
        self.assertIn("```json", markdown)
        self.assertIn("{\"a\":1}", markdown)

    def test_object_needs_collects_source_recovery_reasons(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Needs Sample</h1>
              <section class="ltx_section" id="S1">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                <p class="ltx_p">See Figure <a class="ltx_ref" href="#S4.F4">4</a>.</p>
                <figure id="S4.F4" class="ltx_figure">
                  <figure id="S4.F4.1" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 3: </span>A.</figcaption></figure>
                  <figure id="S4.F4.2" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 4: </span>B.</figcaption></figure>
                </figure>
                <figure class="ltx_float_algorithm"><div class="ltx_listing"></div></figure>
                <figure id="S1.T1" class="ltx_table"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Broken.</figcaption><div>pseudo table</div></figure>
                <figure id="S1.F9" class="ltx_figure"><svg><foreignObject>text</foreignObject></svg></figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        needs = analyze_object_needs(html)
        self.assertTrue(needs.source_required)
        self.assertTrue(needs.strict_panel_rewrite)
        self.assertEqual(
            needs.reasons,
            ["panel-parent-reference", "algorithm-object", "pseudo-table", "foreignobject-figure"],
        )
        self.assertEqual(needs.panel_parent_ids, ["S4.F4"])
        self.assertEqual(needs.pseudo_table_ids, ["S1.T1"])
        self.assertEqual(needs.foreignobject_figure_ids, ["S1.F9"])
        self.assertTrue(needs.algorithm_object_present)
        self.assertEqual(
            needs.source_reason(),
            "panel-parent-reference,algorithm-object,pseudo-table,foreignobject-figure",
        )
        self.assertTrue(needs.needs_strict_panel_rewrite_for("S4.F4"))
        self.assertTrue(needs.needs_source_for_table("S1.T1"))
        self.assertTrue(needs.needs_source_for_figure_text("S1.F9"))

    def test_object_needs_treats_span_listing_as_source_recovery_signal(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <section class="ltx_appendix" id="A1">
                <span class="ltx_listing ltx_lstlisting">
                  <span class="ltx_listingline">Prompt body</span>
                </span>
              </section>
            </article>
            </body>
            </html>
            """
        )

        needs = analyze_object_needs(html)

        self.assertTrue(needs.source_required)
        self.assertTrue(needs.algorithm_object_present)
        self.assertIn("algorithm-object", needs.reasons)

    def test_typewriter_footnote_renders_note_outside_code_span(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Footnote Sample</h1>
              <section class="ltx_section" id="S1">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                <p class="ltx_p">
                  We source from <span class="ltx_text ltx_font_typewriter">skills.sh<span id="footnote1" class="ltx_note ltx_role_footnote"><sup class="ltx_note_mark">1</sup><span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">1</sup><span class="ltx_tag ltx_tag_note"><span class="ltx_text">1</span></span><a href="https://skills.sh/" class="ltx_ref ltx_url">https://skills.sh/</a></span></span></span></span></span>.
                </p>
              </section>
            </article>
            </body>
            </html>
            """
        )

        markdown = convert_arxiv_html_to_raw_markdown(html)

        self.assertIn("`skills.sh`[^1]", markdown)
        self.assertIn("[^1]: https://skills.sh/", markdown)

    def test_footnote_text_preserves_spacing_between_links_and_words(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Footnote Text Sample</h1>
              <p class="ltx_p">
                Ref<span id="footnote1" class="ltx_note ltx_role_footnote"><sup class="ltx_note_mark">1</sup><span class="ltx_note_outer"><span class="ltx_note_content"><sup class="ltx_note_mark">1</sup><span class="ltx_tag ltx_tag_note"><span class="ltx_text">1</span></span><a href="https://www.skillhub.club/" class="ltx_ref ltx_url">https://www.skillhub.club/</a><span class="ltx_text"> and </span><a href="https://skills.sh/" class="ltx_ref ltx_url">https://skills.sh/</a><span class="ltx_text">.</span></span></span></span>
              </p>
            </article>
            </body>
            </html>
            """
        )

        markdown = convert_arxiv_html_to_raw_markdown(html)

        self.assertIn("[^1]: https://www.skillhub.club/ and https://skills.sh/.", markdown)

    def test_numbered_h4_heading_gets_block_anchor(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Heading Sample</h1>
              <section class="ltx_section" id="S2">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">2 </span>Method</h2>
                <section class="ltx_subsection" id="S2.SS3">
                  <h3 class="ltx_title ltx_title_subsection"><span class="ltx_tag ltx_tag_subsection">2.3 </span>Implementation Details</h3>
                  <section class="ltx_subsubsection" id="S2.SS3.SSS1">
                    <h4 class="ltx_title ltx_title_subsubsection"><span class="ltx_tag ltx_tag_subsubsection">2.3.1 </span>Data Setup</h4>
                    <p class="ltx_p">Body.</p>
                  </section>
                </section>
              </section>
            </article>
            </body>
            </html>
            """
        )

        markdown = convert_arxiv_html_to_raw_markdown(html)

        self.assertIn("#### 2.3.1 Data Setup ^sec-2-3-1", markdown)

    def test_algorithm_without_html_listing_uses_source_algorithm_body(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Algorithm Sample</h1>
              <section class="ltx_section" id="S1">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Method</h2>
                <figure id="alg1" class="ltx_float ltx_float_algorithm">
                  <p class="ltx_p"><span class="ltx_text ltx_font_bold">Algorithm 1</span> Demo Loop</p>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[SourceObject(kind="alg", label="alg:demo", number="1", caption="Demo Loop")],
            reference_paragraphs=[],
            panel_groups=[],
            algorithms=[
                SourceAlgorithm(
                    label="alg:demo",
                    number="1",
                    caption="Demo Loop",
                    require="Input data",
                    ensure="Trained agent",
                    steps=["Initialize frontier", "Evaluate candidate"],
                )
            ],
        )

        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)

        self.assertIn("**Algorithm 1.** Demo Loop", markdown)
        self.assertIn("Require: Input data", markdown)
        self.assertIn("Ensure: Trained agent", markdown)
        self.assertIn("`1:` Initialize frontier", markdown)

    def test_algorithm_reference_label_uses_algorithm_number_when_html_ref_tag_is_section_number(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">EvoSkill</h1>
              <section class="ltx_section" id="S2">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">2 </span>Methodology</h2>
                <section class="ltx_subsection" id="S2.SS2">
                  <h3 class="ltx_title ltx_title_subsection"><span class="ltx_tag ltx_tag_subsection">2.2 </span>EvoSkill Loop</h3>
                  <figure id="alg1" class="ltx_float ltx_float_algorithm">
                    <p class="ltx_p"><span class="ltx_text ltx_font_bold">Algorithm 1</span> Demo Loop</p>
                  </figure>
                  <p class="ltx_p">See Algorithm <a href="#alg1" class="ltx_ref"><span class="ltx_text ltx_ref_tag">2.2</span></a>.</p>
                </section>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[],
            reference_paragraphs=[],
            panel_groups=[],
            algorithms=[
                SourceAlgorithm(
                    label="alg:demo",
                    number="1",
                    caption="Demo Loop",
                    require="Input data",
                    ensure="Trained agent",
                    steps=["Initialize frontier"],
                )
            ],
        )

        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)

        self.assertIn("Algorithm [1](#^alg-1)", markdown)

    def test_object_needs_collects_object_ids_for_pseudo_tables_and_foreignobject_figures(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Needs Id Sample</h1>
              <section class="ltx_section" id="S1">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                <figure id="S1.T1" class="ltx_table"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Pseudo.</figcaption><div>pseudo</div></figure>
                <figure id="S1.F9" class="ltx_figure"><svg><foreignObject>text</foreignObject></svg></figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        needs = analyze_object_needs(html)
        self.assertEqual(needs.pseudo_table_ids, ["S1.T1"])
        self.assertEqual(needs.foreignobject_figure_ids, ["S1.F9"])

    def test_ingest_html_local_sample_creates_obsidian_ready_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sample_dir = root / "sample"
            sample_dir.mkdir(parents=True, exist_ok=True)
            html_path = sample_dir / "sample.html"
            image_path = sample_dir / "x1.png"
            output_root = root / "bundles"
            work_root = root / "work"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head>
                    <meta charset="utf-8"/>
                    <title>Synthetic Sample</title>
                    <base href="https://arxiv.org/html/9999.00001v1/"/>
                    </head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Synthetic Sample</h1>
                      <div class="ltx_authors">
                        <span class="ltx_creator ltx_role_author"><span class="ltx_personname">Author A</span></span>
                      </div>
                      <div class="ltx_abstract">
                        <p class="ltx_p" id="abs.p1">Abstract paragraph.</p>
                      </div>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Section</h2>
                        <div class="ltx_para" id="S1.p1">
                          <p class="ltx_p" id="S1.p1.1">See Figure <a class="ltx_ref" href="#S1.F1">1</a>.</p>
                        </div>
                        <figure class="ltx_figure" id="S1.F1">
                          <img alt="Synthetic figure" src="x1.png"/>
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 1: </span>Example figure.</figcaption>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )
            image_path.write_bytes(b"not-a-real-png-but-good-enough")

            with patch("builtins.print") as print_mock:
                exit_code = main(
                    [
                        "ingest",
                        str(html_path),
                        "--output-root",
                        str(output_root),
                        "--work-root",
                        str(work_root),
                        "--no-obsidian-publish",
                    ]
                )

            self.assertEqual(exit_code, 0)
            print_mock.assert_called_once()
            bundle_dir = Path(print_mock.call_args.args[0])

            self.assertTrue((bundle_dir / "source" / "original.html").exists())
            self.assertTrue((bundle_dir / "source" / "fetch.json").exists())
            self.assertTrue((bundle_dir / "raw.md").exists())
            self.assertFalse((bundle_dir / "source" / "original.pdf").exists())
            self.assertFalse((bundle_dir / "source" / "original-source.tar.gz").exists())
            self.assertTrue((bundle_dir / "assets" / "images" / "x1.png").exists())
            self.assertTrue((bundle_dir / "manifest.json").exists())
            self.assertFalse((bundle_dir / "paper.md").exists())
            self.assertFalse(work_root.exists())

            manifest = (bundle_dir / "manifest.json").read_text(encoding="utf-8")
            self.assertIn('"kind": "arxiv"', manifest)
            self.assertIn('"canonical_id": "arxiv:9999.00001"', manifest)
            self.assertIn('"source_entry": "source/original.html"', manifest)

            fetch_trace = (bundle_dir / "source" / "fetch.json").read_text(encoding="utf-8")
            self.assertIn('"input_type": "local_html"', fetch_trace)
            self.assertNotIn('"object_needs"', fetch_trace)
            self.assertNotIn('"source_evidence"', fetch_trace)

            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("![Synthetic figure](assets/images/x1.png)", markdown)
            self.assertIn("[1](#^fig-1)", markdown)
            self.assertIn("## 1 Section ^sec-1", markdown)
            self.assertIn("Figure 1: Example figure. ^fig-1", markdown)
            self.assertNotIn("<a id=", markdown)
            self.assertNotIn("^S1-p1-1", markdown)

    def test_localized_assets_do_not_collide_on_duplicate_basenames(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sample_dir = root / "sample"
            (sample_dir / "a").mkdir(parents=True, exist_ok=True)
            (sample_dir / "b").mkdir(parents=True, exist_ok=True)
            html_path = sample_dir / "sample.html"
            (sample_dir / "a" / "x1.png").write_bytes(b"a")
            (sample_dir / "b" / "x1.png").write_bytes(b"b")

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Collision Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Section</h2>
                        <figure class="ltx_figure" id="S1.F1">
                          <img alt="A" src="a/x1.png"/>
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 1: </span>A.</figcaption>
                        </figure>
                        <figure class="ltx_figure" id="S1.F2">
                          <img alt="B" src="b/x1.png"/>
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 2: </span>B.</figcaption>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("assets/images/a__x1.png", markdown)
            self.assertIn("assets/images/b__x1.png", markdown)
            self.assertTrue((bundle_dir / "assets" / "images" / "a__x1.png").exists())
            self.assertTrue((bundle_dir / "assets" / "images" / "b__x1.png").exists())

    def test_publish_bundle_materializes_split_obsidian_raw_view(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle_dir = root / "bundle"
            (bundle_dir / "source").mkdir(parents=True, exist_ok=True)
            (bundle_dir / "assets" / "images").mkdir(parents=True, exist_ok=True)
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)

            (bundle_dir / "raw.md").write_text(
                dedent(
                    """\
                    # Example Paper

                    ## Abstract

                    Abstract body.

                    ## 1 Introduction ^sec-1

                    Main body with [2025](#^bib-bib1), [Appendix A](#^sec-a), [3.3](#3-3-adaptive-curriculum-learning), and SkillRouter[^1].

                    Table 1: Main table. ^tbl-1

                    ### 3.3 Adaptive Curriculum Learning

                    ## Appendix A Extra ^sec-a

                    Appendix body with [Introduction](#^sec-1), [2025](#^bib-bib1), and [Table 1](#^tbl-1).

                    ## References

                    - Ref one. ^bib-bib1

                    [^1]: https://github.com/example/repo
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "assets" / "images" / "x1.png").write_bytes(b"img")
            (bundle_dir / "source" / ".atlas_forge").mkdir(parents=True, exist_ok=True)
            (bundle_dir / "source" / ".atlas_forge" / "source-references.json").write_text(
                '{"bibliography_entries":[{"key":"bib1","raw_text":"Ref one.","target_kind":"paper"}]}',
                encoding="utf-8",
            )
            (bundle_dir / "source" / "fetch.json").write_text(
                dedent(
                    """\
                    {
                      "input_type": "arxiv_html",
                      "title": "Example Paper",
                      "authors": ["Ada Lovelace", "Grace Hopper"],
                      "year": 2026,
                      "venue": "arXiv",
                      "doi": "",
                      "arxiv_id": "2600.00001",
                      "arxiv_version": "2600.00001v1",
                      "abstract": "Abstract body.",
                      "source_url": "https://arxiv.org/abs/2600.00001v1",
                      "html_url": "https://arxiv.org/html/2600.00001v1",
                      "html_path": "/tmp/original.html",
                      "pdf_url": "https://arxiv.org/pdf/2600.00001v1.pdf",
                      "pdf_path": "/tmp/original.pdf"
                    }
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "manifest.json").write_text(
                dedent(
                    """\
                    {
                      "kind": "arxiv",
                      "canonical_id": "arxiv:2600.00001",
                      "source_url": "https://arxiv.org/abs/2600.00001v1",
                      "captured_at": "2026-04-12T12:00:00+08:00",
                      "bundle_version": 1,
                      "raw_entry": "raw.md",
                      "source_entry": "source/original.html",
                      "asset_root": "assets"
                    }
                    """
                ),
                encoding="utf-8",
            )

            published_dir = publish_bundle(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
            )

            self.assertEqual(
                published_dir.resolve().relative_to(vault_root.resolve()).as_posix(),
                "Atlas/raw/papers/example-paper--2600.00001v1",
            )
            main_note = published_dir / "example-paper--2600.00001v1.md"
            appendix_note = published_dir / "example-paper.appendix.md"
            references_note = published_dir / "example-paper.references.md"
            self.assertTrue(main_note.exists())
            self.assertTrue(appendix_note.exists())
            self.assertTrue(references_note.exists())
            self.assertTrue((published_dir / "assets" / "images" / "x1.png").exists())
            self.assertTrue((published_dir / ".atlas_forge" / "source-references.json").exists())
            self.assertFalse((published_dir / "source").exists())
            self.assertFalse((published_dir / "manifest.json").exists())

            main_text = main_note.read_text(encoding="utf-8")
            self.assertIn('kind: "raw_paper"', main_text)
            self.assertIn('canonical_id: "arxiv:2600.00001"', main_text)
            self.assertIn('version_id: "2600.00001v1"', main_text)
            self.assertIn('upstream_url: "https://arxiv.org/abs/2600.00001v1"', main_text)
            self.assertIn("year: 2026", main_text)
            self.assertIn('- "Ada Lovelace"', main_text)
            self.assertNotIn("## Companion Notes", main_text)
            self.assertIn("## Appendix", main_text)
            self.assertIn("## References", main_text)
            self.assertIn("[Appendix](./example-paper.appendix.md)", main_text)
            self.assertIn("[References](./example-paper.references.md)", main_text)
            self.assertIn("[2025](./example-paper.references.md#^bib-bib1)", main_text)
            self.assertIn("[Appendix A](./example-paper.appendix.md#^sec-a)", main_text)
            self.assertIn("[3.3](#33-adaptive-curriculum-learning)", main_text)
            self.assertIn("## 1 Introduction ^sec-1", main_text)
            self.assertIn("[^1]: https://github.com/example/repo", main_text)
            self.assertNotIn("## Appendix A Extra", main_text)

            appendix_text = appendix_note.read_text(encoding="utf-8")
            self.assertNotIn("---", appendix_text)
            self.assertIn("## Appendix A Extra", appendix_text)
            self.assertIn("[Introduction](./example-paper--2600.00001v1.md#^sec-1)", appendix_text)
            self.assertIn("[2025](./example-paper.references.md#^bib-bib1)", appendix_text)
            self.assertIn("[Table 1](./example-paper--2600.00001v1.md#^tbl-1)", appendix_text)
            self.assertIn("## Appendix A Extra ^sec-a", appendix_text)
            self.assertNotIn("[^1]: https://github.com/example/repo", appendix_text)
            self.assertNotIn("## Companion Notes", appendix_text)

            references_text = references_note.read_text(encoding="utf-8")
            self.assertNotIn("---", references_text)
            self.assertIn("## References", references_text)
            self.assertIn("- Ref one. ^bib-bib1", references_text)
            self.assertNotIn("## Companion Notes", references_text)

            raw_index = build_raw_index(vault_root=vault_root, raw_root="Atlas/raw/papers")
            self.assertEqual(len(raw_index), 1)
            self.assertEqual(raw_index[0].canonical_id, "arxiv:2600.00001")
            self.assertEqual(raw_index[0].note_path, "Atlas/raw/papers/example-paper--2600.00001v1/example-paper--2600.00001v1.md")

    def test_publish_split_ignores_headings_inside_fenced_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)
            bundle_dir = root / "bundle"
            (bundle_dir / "source").mkdir(parents=True, exist_ok=True)
            (bundle_dir / "raw.md").write_text(
                dedent(
                    """\
                    # Example

                    ## Appendix A Example ^sec-a

                    ```text
                    ## Appendix B Should Stay Inside Code
                    line 2
                    ```
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "source" / "fetch.json").write_text(
                '{"input_type":"arxiv_html","title":"Example","authors":["Ada"],"year":2026,"venue":"arXiv","doi":"","arxiv_id":"2600.00003","arxiv_version":"2600.00003v1","abstract":"","source_url":"https://arxiv.org/abs/2600.00003v1","html_url":"https://arxiv.org/html/2600.00003v1","html_path":"/tmp/original.html","pdf_url":"","pdf_path":""}',
                encoding="utf-8",
            )
            (bundle_dir / "manifest.json").write_text(
                '{"kind":"arxiv","canonical_id":"arxiv:2600.00003","source_url":"https://arxiv.org/abs/2600.00003v1"}',
                encoding="utf-8",
            )

            published_dir = publish_bundle(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
            )

            appendix_text = (published_dir / "example.appendix.md").read_text(encoding="utf-8")
            self.assertIn("```text", appendix_text)
            self.assertIn("## Appendix B Should Stay Inside Code", appendix_text)
            self.assertIn("```", appendix_text)

    def test_publish_split_keeps_outer_four_backtick_fence_open_across_inner_triple_fences(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)
            bundle_dir = root / "bundle"
            (bundle_dir / "source").mkdir(parents=True, exist_ok=True)
            (bundle_dir / "raw.md").write_text(
                dedent(
                    """\
                    # Example

                    ## Appendix A Example ^sec-a

                    ````text
                    # Prompt

                    ```bash
                    echo hi
                    ```

                    ## Found Skills
                    - skill
                    ````

                    ## Appendix B After Prompt ^sec-b

                    clean body
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "source" / "fetch.json").write_text(
                '{"input_type":"arxiv_html","title":"Example","authors":["Ada"],"year":2026,"arxiv_id":"2600.00004","arxiv_version":"2600.00004v1","source_url":"https://arxiv.org/abs/2600.00004v1","html_url":"https://arxiv.org/html/2600.00004v1","html_path":"/tmp/original.html","pdf_url":"","pdf_path":""}',
                encoding="utf-8",
            )
            (bundle_dir / "manifest.json").write_text(
                '{"kind":"arxiv","canonical_id":"arxiv:2600.00004","source_url":"https://arxiv.org/abs/2600.00004v1"}',
                encoding="utf-8",
            )

            published_dir = publish_bundle(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
            )

            appendix_text = (published_dir / "example.appendix.md").read_text(encoding="utf-8")
            self.assertIn("## Found Skills", appendix_text)
            self.assertIn("## Appendix B After Prompt ^sec-b", appendix_text)
            self.assertIn("````text", appendix_text)
            self.assertNotIn("## Appendix B After Prompt ^sec-b\n\n```", appendix_text)

    def test_publish_bundle_falls_back_to_paper_slug_when_title_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            bundle_dir = root / "bundle"
            (bundle_dir / "source").mkdir(parents=True, exist_ok=True)
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)

            (bundle_dir / "raw.md").write_text("# Untitled\n", encoding="utf-8")
            (bundle_dir / "source" / "fetch.json").write_text(
                dedent(
                    """\
                    {
                      "input_type": "arxiv_html",
                      "title": "",
                      "authors": [],
                      "year": 2026,
                      "arxiv_id": "2600.00002",
                      "arxiv_version": "2600.00002v1",
                      "source_url": "https://arxiv.org/abs/2600.00002v1"
                    }
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "manifest.json").write_text(
                dedent(
                    """\
                    {
                      "kind": "arxiv",
                      "canonical_id": "arxiv:2600.00002",
                      "source_url": "https://arxiv.org/abs/2600.00002v1"
                    }
                    """
                ),
                encoding="utf-8",
            )

            published_dir = publish_bundle(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
            )

            self.assertEqual(
                published_dir.resolve().relative_to(vault_root.resolve()).as_posix(),
                "Atlas/raw/papers/paper--2600.00002v1",
            )
            self.assertTrue((published_dir / "paper--2600.00002v1.md").exists())

    def test_ingest_cli_uses_yaml_defaults_when_only_arxiv_id_is_given(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir).resolve()
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)
            (root / "atlas_forge.yaml").write_text(
                dedent(
                    f"""\
                    paths:
                      bundle_root: data/bundles
                      work_root: data/work
                    obsidian:
                      enabled: true
                      vault_root: {vault_root}
                      raw_root: Atlas/raw/papers
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = root / "data" / "bundles" / "paper"
            published_dir = vault_root / "Atlas" / "raw" / "papers" / "paper--2600.00001v1"
            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="Example Paper",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2600.00001",
                arxiv_version="2600.00001v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2600.00001v1",
                html_url="https://arxiv.org/html/2600.00001v1",
                html_path=str(root / "data" / "work" / "source" / "original.html"),
                pdf_url="https://arxiv.org/pdf/2600.00001v1.pdf",
                pdf_path=str(root / "data" / "work" / "source" / "original.pdf"),
            )

            with ExitStack() as stack:
                stack.enter_context(patch("atlas_forge.runtime.paths.Path.cwd", return_value=root))
                stack.enter_context(patch("atlas_forge.sources.arxiv.ingest.Path.cwd", return_value=root))
                fetch_mock = stack.enter_context(
                    patch("atlas_forge.sources.arxiv.ingest.fetch_html_input", return_value=fetch_result)
                )
                draft_mock = stack.enter_context(
                    patch(
                        "atlas_forge.sources.arxiv.ingest.build_arxiv_bundle_draft",
                        return_value=BundleDraft(
                            kind="arxiv",
                            title="Example Paper",
                            source_key="2600.00001v1",
                            canonical_id="arxiv:2600.00001",
                            raw_markdown="# Example Paper\n",
                            source_url="https://arxiv.org/abs/2600.00001v1",
                        ),
                    )
                )
                bundle_mock = stack.enter_context(
                    patch("atlas_forge.sources.arxiv.ingest.create_raw_bundle", return_value=bundle_dir)
                )
                publish_mock = stack.enter_context(
                    patch("atlas_forge.sources.arxiv.ingest.publish_bundle", return_value=published_dir)
                )
                cleanup_mock = stack.enter_context(patch("atlas_forge.sources.arxiv.ingest.cleanup_job_root"))
                failed_cleanup_mock = stack.enter_context(patch("atlas_forge.sources.arxiv.ingest.cleanup_failed_job"))
                print_mock = stack.enter_context(patch("builtins.print"))

                exit_code = main(["ingest", "2602.08234"])

            self.assertEqual(exit_code, 0)
            fetch_mock.assert_called_once()
            self.assertEqual(fetch_mock.call_args.args[0], "2602.08234")
            self.assertEqual(fetch_mock.call_args.args[1], (root / "data" / "work").resolve())
            draft_mock.assert_called_once_with(fetch_result)
            bundle_mock.assert_called_once()
            self.assertEqual(bundle_mock.call_args.kwargs["output_root"], (root / "data" / "bundles").resolve())
            publish_mock.assert_called_once_with(
                bundle_dir=bundle_dir,
                vault_root=vault_root.resolve(),
                raw_root="Atlas/raw/papers",
            )
            cleanup_mock.assert_called_once_with((root / "data" / "work").resolve())
            failed_cleanup_mock.assert_not_called()
            print_mock.assert_called_once_with(str(bundle_dir))

    def test_build_arxiv_bundle_draft_writes_source_reference_catalog_sidecar(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>Example</h1></article></body></html>",
                encoding="utf-8",
            )
            pdf_path = root / "original.pdf"
            pdf_path.write_bytes(b"%PDF")

            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="Example Paper",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2600.00001",
                arxiv_version="2600.00001v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2600.00001v1",
                html_url="https://arxiv.org/html/2600.00001v1",
                html_path=str(html_path),
                pdf_url="https://arxiv.org/pdf/2600.00001v1.pdf",
                pdf_path=str(pdf_path),
            )
            tarball_path = root / "original-source.tar.gz"
            tarball_path.write_bytes(b"tarball")
            reference_catalog = SourceReferenceCatalog(
                tarball_path=str(tarball_path),
                latex_main_file="main.tex",
                bibliography_entries=[
                    SourceBibliographyEntry(
                        key="tongyi2025",
                        raw_text="T. D. Team et al. (2025) Tongyi DeepResearch technical report.",
                        title="Tongyi DeepResearch technical report",
                        year=2025,
                        arxiv_id="2510.24701",
                    )
                ],
            )

            with ExitStack() as stack:
                stack.enter_context(patch.object(arxiv_draft, "analyze_object_needs", return_value=ObjectNeeds()))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_evidence", return_value=(None, "")))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_reference_catalog", return_value=reference_catalog))
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "plan_localized_image_assets",
                        return_value=("# Example Paper\n", []),
                    )
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "convert_arxiv_html_to_raw_markdown",
                        return_value="# Example Paper\n",
                    )
                )

                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            targets = {bundle_file.target_path.as_posix() for bundle_file in draft.source_files}
            self.assertIn("source/.atlas_forge/source-references.json", targets)
            self.assertIn("source/.atlas_forge/original-source.tar.gz", targets)

    def test_build_arxiv_bundle_draft_creates_fallback_markdown_for_arxiv_abs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><head><title>SkillClaw</title></head><body><h1>SkillClaw</h1></body></html>",
                encoding="utf-8",
            )
            pdf_path = root / "original.pdf"
            pdf_path.write_bytes(b"%PDF")
            tarball_path = root / "original-source.tar.gz"
            tarball_path.write_bytes(b"tarball")

            fetch_result = HtmlFetchResult(
                input_type="arxiv_abs",
                title="SkillClaw: Let Skills Evolve Collectively with Agentic Evolver",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2604.08377",
                arxiv_version="2604.08377v1",
                abstract="Agents evolve skills collectively.",
                source_url="https://arxiv.org/abs/2604.08377v1",
                html_url="https://arxiv.org/abs/2604.08377v1",
                html_path=str(html_path),
                pdf_url="https://arxiv.org/pdf/2604.08377v1.pdf",
                pdf_path=str(pdf_path),
            )
            reference_catalog = SourceReferenceCatalog(
                tarball_path=str(tarball_path),
                latex_main_file="main.tex",
                bibliography_entries=[
                    SourceBibliographyEntry(
                        key="xia2026skillrl",
                        raw_text="SkillRL raw",
                        title="SkillRL: Evolving Agents via Recursive Skill-Augmented Reinforcement Learning",
                        authors=["Xia, Peng"],
                        year=2026,
                        arxiv_id="2602.08234",
                    )
                ],
            )

            with patch.object(arxiv_draft, "_maybe_load_source_reference_catalog", return_value=reference_catalog):
                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            self.assertIn("## Abstract", draft.raw_markdown)
            self.assertIn("Agents evolve skills collectively.", draft.raw_markdown)
            self.assertIn("## References", draft.raw_markdown)
            self.assertIn("^bib-1", draft.raw_markdown)
            self.assertIn("arXiv:2602.08234", draft.raw_markdown)

    def test_build_arxiv_bundle_draft_synthesizes_source_references_when_html_refs_are_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>Trace2Skill</h1></article></body></html>",
                encoding="utf-8",
            )
            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="Trace2Skill",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2603.25158",
                arxiv_version="2603.25158v3",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2603.25158v3",
                html_url="https://arxiv.org/html/2603.25158v3",
                html_path=str(html_path),
                pdf_url="",
                pdf_path="",
            )
            tarball_path = root / "original-source.tar.gz"
            tarball_path.write_bytes(b"tarball")
            reference_catalog = SourceReferenceCatalog(
                tarball_path=str(tarball_path),
                latex_main_file="main.tex",
                bibliography_entries=[
                    SourceBibliographyEntry(
                        key="skillsbench2026",
                        raw_text="SkillsBench raw",
                        title="SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks",
                        authors=["Li, Xiangyi"],
                        year=2026,
                        arxiv_id="2602.12670",
                    ),
                    SourceBibliographyEntry(
                        key="skillrl2026",
                        raw_text="SkillRL raw",
                        title="SkillRL: Evolving Agents via Recursive Skill-Augmented Reinforcement Learning",
                        authors=["Xia, Peng"],
                        year=2026,
                        arxiv_id="2602.08234",
                    ),
                ],
            )

            with ExitStack() as stack:
                stack.enter_context(patch.object(arxiv_draft, "analyze_object_needs", return_value=ObjectNeeds()))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_evidence", return_value=(None, "")))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_reference_catalog", return_value=reference_catalog))
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "plan_localized_image_assets",
                        return_value=("# Trace2Skill\n\n## References\n\n## Appendix A Notes\n", []),
                    )
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "convert_arxiv_html_to_raw_markdown",
                        return_value="# Trace2Skill\n\n## References\n\n## Appendix A Notes\n",
                    )
                )

                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            self.assertIn("## References", draft.raw_markdown)
            self.assertIn("SkillsBench: Benchmarking How Well Agent Skills Work Across Diverse Tasks", draft.raw_markdown)
            self.assertIn("SkillRL: Evolving Agents via Recursive Skill-Augmented Reinforcement Learning", draft.raw_markdown)
            self.assertIn("^bib-1", draft.raw_markdown)
            self.assertIn("^bib-2", draft.raw_markdown)
            self.assertIn("## Appendix A Notes", draft.raw_markdown)

    def test_build_arxiv_bundle_draft_rewrites_appendix_cards_from_source_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>SkillX</h1></article></body></html>",
                encoding="utf-8",
            )
            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="SkillX",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2604.04804",
                arxiv_version="2604.04804v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2604.04804v1",
                html_url="https://arxiv.org/html/2604.04804v1",
                html_path=str(html_path),
                pdf_url="",
                pdf_path="",
            )
            source_evidence = SourceEvidence(
                tarball_path=str(root / "original-source.tar.gz"),
                latex_main_file="main.tex",
                objects=[],
                reference_paragraphs=[],
                panel_groups=[],
                bibliography_entries=[
                    SourceBibliographyEntry(
                        key="vu2024judge",
                        raw_text="Judge paper raw",
                        title="Foundational Auto-Raters",
                        authors=["Vu, Tu"],
                        year=2024,
                        rendered_anchor="bib-1",
                    )
                ],
                appendix_sections=[
                    SourceAppendixSection(
                        title="Plan Extract Prompt",
                        markdown=dedent(
                            r"""\
                            You are a **Planning Expert**.

                            - Understand Capabilities
                            - Abstract into a Plan
                            - Compare to \cite{vu2024judge}
                            """
                        ),
                    )
                ],
            )
            reference_catalog = SourceReferenceCatalog(
                tarball_path=str(root / "original-source.tar.gz"),
                latex_main_file="main.tex",
                bibliography_entries=[
                    SourceBibliographyEntry(
                        key="vu2024judge",
                        raw_text="Judge paper raw",
                        title="Foundational Auto-Raters",
                        authors=["Vu, Tu"],
                        year=2024,
                        rendered_anchor="bib-1",
                    )
                ],
            )

            html_markdown = dedent(
                """\
                # SkillX

                Existing citation [7](#^bib-7).

                ## Appendix C Main Prompt Use For `SkillX` ^sec-c

                ### C.4 Plan Extract Prompt ^sec-c-4

                **Plan Extract Prompt**

                `---`
                `name``:``broken`

                ### C.5 Merge Prompt ^sec-c-5

                merge body
                """
            )

            with ExitStack() as stack:
                stack.enter_context(patch.object(arxiv_draft, "analyze_object_needs", return_value=ObjectNeeds(source_required=True)))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_evidence", return_value=(source_evidence, "appendix-card")))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_reference_catalog", return_value=reference_catalog))
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "plan_localized_image_assets",
                        return_value=(html_markdown, []),
                    )
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "convert_arxiv_html_to_raw_markdown",
                        return_value=html_markdown,
                    )
                )

                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            self.assertIn("### C.4 Plan Extract Prompt ^sec-c-4", draft.raw_markdown)
            self.assertIn("You are a **Planning Expert**.", draft.raw_markdown)
            self.assertIn("- Understand Capabilities", draft.raw_markdown)
            self.assertNotIn("`name``:``broken`", draft.raw_markdown)
            self.assertIn("### C.5 Merge Prompt ^sec-c-5", draft.raw_markdown)
            self.assertIn("[1](#^bib-1)", draft.raw_markdown)
            self.assertNotIn(r"\cite{vu2024judge}", draft.raw_markdown)

    def test_build_arxiv_bundle_draft_inserts_missing_source_algorithm_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>EvoSkill</h1></article></body></html>",
                encoding="utf-8",
            )
            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="EvoSkill",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2603.02766",
                arxiv_version="2603.02766v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2603.02766v1",
                html_url="https://arxiv.org/html/2603.02766v1",
                html_path=str(html_path),
                pdf_url="",
                pdf_path="",
            )
            source_evidence = SourceEvidence(
                tarball_path=str(root / "original-source.tar.gz"),
                latex_main_file="main.tex",
                objects=[],
                reference_paragraphs=[],
                panel_groups=[],
                algorithms=[
                    SourceAlgorithm(
                        label="alg:skill-loop",
                        number="1",
                        caption="EvoSkill Loop",
                        require="Executor agent A",
                        ensure="Best program",
                        steps=["Collect failures", "Update frontier"],
                    )
                ],
            )

            html_markdown = dedent(
                """\
                # EvoSkill

                Algorithm [2.2](#^alg-1) motivates the loop.
                """
            )

            with ExitStack() as stack:
                stack.enter_context(patch.object(arxiv_draft, "analyze_object_needs", return_value=ObjectNeeds(source_required=True)))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_evidence", return_value=(source_evidence, "algorithm-object")))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_reference_catalog", return_value=None))
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "plan_localized_image_assets",
                        return_value=(html_markdown, []),
                    )
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "convert_arxiv_html_to_raw_markdown",
                        return_value=html_markdown,
                    )
                )

                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            self.assertIn("**Algorithm 1.** EvoSkill Loop ^alg-1", draft.raw_markdown)
            self.assertIn("Require: Executor agent A", draft.raw_markdown)
            self.assertIn("1. Collect failures", draft.raw_markdown)

    def test_build_arxiv_bundle_draft_rewrite_ignores_unanchored_inner_headings_when_cutting_section(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>How Well</h1></article></body></html>",
                encoding="utf-8",
            )
            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="How Well",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2604.04323",
                arxiv_version="2604.04323v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2604.04323v1",
                html_url="https://arxiv.org/html/2604.04323v1",
                html_path=str(html_path),
                pdf_url="",
                pdf_path="",
            )
            source_evidence = SourceEvidence(
                tarball_path=str(root / "original-source.tar.gz"),
                latex_main_file="main.tex",
                objects=[],
                reference_paragraphs=[],
                panel_groups=[],
                appendix_sections=[
                    SourceAppendixSection(
                        title="Agentic search protocol.",
                        markdown=dedent(
                            """\
                            Intro from source.

                            ````text
                            # Finding Skills

                            ## Found Skills
                            - example
                            ````
                            """
                        ),
                    )
                ],
            )
            html_markdown = dedent(
                """\
                # How Well

                ## Appendix A Skill Search Engine Details ^sec-a

                #### Agentic search protocol.

                broken intro

                ## Found Skills

                - broken old block

                ## Appendix B Experiment Details ^sec-b

                next section
                """
            )

            with ExitStack() as stack:
                stack.enter_context(patch.object(arxiv_draft, "analyze_object_needs", return_value=ObjectNeeds(source_required=True)))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_evidence", return_value=(source_evidence, "appendix-card")))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_reference_catalog", return_value=None))
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "plan_localized_image_assets",
                        return_value=(html_markdown, []),
                    )
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "convert_arxiv_html_to_raw_markdown",
                        return_value=html_markdown,
                    )
                )

                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            self.assertIn("Intro from source.", draft.raw_markdown)
            self.assertIn("## Appendix B Experiment Details ^sec-b", draft.raw_markdown)
            self.assertNotIn("- broken old block", draft.raw_markdown)
            self.assertEqual(draft.raw_markdown.count("## Found Skills"), 1)

    def test_build_arxiv_bundle_draft_rewrite_converges_after_exposing_hidden_heading(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>How Well</h1></article></body></html>",
                encoding="utf-8",
            )
            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="How Well",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2604.04323",
                arxiv_version="2604.04323v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2604.04323v1",
                html_url="https://arxiv.org/html/2604.04323v1",
                html_path=str(html_path),
                pdf_url="",
                pdf_path="",
            )
            source_evidence = SourceEvidence(
                tarball_path=str(root / "original-source.tar.gz"),
                latex_main_file="main.tex",
                objects=[],
                reference_paragraphs=[],
                panel_groups=[],
                appendix_sections=[
                    SourceAppendixSection(
                        title="Agentic search protocol.",
                        markdown=dedent(
                            """\
                            Intro from source.

                            ````text
                            # Finding Skills

                            ## Found Skills
                            - example
                            ```
                            ````
                            """
                        ),
                    )
                ],
            )
            html_markdown = dedent(
                """\
                # How Well

                ## Appendix A Skill Search Engine Details ^sec-a

                #### Agentic search protocol.

                broken intro

                ```
                ## Appendix B Experiment Details ^sec-b

                next section
                """
            )

            with ExitStack() as stack:
                stack.enter_context(patch.object(arxiv_draft, "analyze_object_needs", return_value=ObjectNeeds(source_required=True)))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_evidence", return_value=(source_evidence, "appendix-card")))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_reference_catalog", return_value=None))
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "plan_localized_image_assets",
                        return_value=(html_markdown, []),
                    )
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "convert_arxiv_html_to_raw_markdown",
                        return_value=html_markdown,
                    )
                )

                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            self.assertEqual(draft.raw_markdown.count("## Found Skills"), 1)
            self.assertIn("## Appendix B Experiment Details ^sec-b", draft.raw_markdown)
            self.assertIn("````\n\n## Appendix B Experiment Details", draft.raw_markdown)

    def test_publish_bundle_copies_pdf_for_arxiv_abs_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)
            bundle_dir = root / "bundle"
            (bundle_dir / "source").mkdir(parents=True, exist_ok=True)
            (bundle_dir / "raw.md").write_text(
                dedent(
                    """\
                    # SkillClaw: Let Skills Evolve Collectively with Agentic Evolver

                    > arXiv does not currently expose an HTML article page for this paper.

                    ## References

                    - Example reference. ^bib-1
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "source" / "fetch.json").write_text(
                dedent(
                    """\
                    {
                      "input_type": "arxiv_abs",
                      "title": "SkillClaw: Let Skills Evolve Collectively with Agentic Evolver",
                      "authors": ["Ada Lovelace"],
                      "year": 2026,
                      "venue": "arXiv",
                      "doi": "",
                      "arxiv_id": "2604.08377",
                      "arxiv_version": "2604.08377v1",
                      "abstract": "Abstract body.",
                      "source_url": "https://arxiv.org/abs/2604.08377v1",
                      "html_url": "https://arxiv.org/abs/2604.08377v1",
                      "html_path": "/tmp/original.html",
                      "pdf_url": "https://arxiv.org/pdf/2604.08377v1.pdf",
                      "pdf_path": "/tmp/original.pdf"
                    }
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "source" / "original.pdf").write_bytes(b"%PDF-1.7 fallback")
            (bundle_dir / "manifest.json").write_text(
                dedent(
                    """\
                    {
                      "kind": "arxiv",
                      "canonical_id": "arxiv:2604.08377",
                      "source_url": "https://arxiv.org/abs/2604.08377v1"
                    }
                    """
                ),
                encoding="utf-8",
            )

            published_dir = publish_bundle(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
            )

            main_text = (published_dir / "skillclaw--2604.08377v1.md").read_text(encoding="utf-8")
            self.assertIn("## PDF", main_text)
            self.assertIn("[PDF](./skillclaw--2604.08377v1.pdf)", main_text)
            self.assertTrue((published_dir / "skillclaw--2604.08377v1.pdf").exists())

    def test_build_arxiv_bundle_draft_keeps_working_when_source_reference_catalog_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>Example</h1></article></body></html>",
                encoding="utf-8",
            )
            fetch_result = HtmlFetchResult(
                input_type="arxiv_html",
                title="Example Paper",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2600.00001",
                arxiv_version="2600.00001v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2600.00001v1",
                html_url="https://arxiv.org/html/2600.00001v1",
                html_path=str(html_path),
                pdf_url="",
                pdf_path="",
            )

            with ExitStack() as stack:
                stack.enter_context(patch.object(arxiv_draft, "analyze_object_needs", return_value=ObjectNeeds()))
                stack.enter_context(patch.object(arxiv_draft, "_maybe_load_source_evidence", return_value=(None, "")))
                stack.enter_context(
                    patch.object(arxiv_draft, "fetch_source_reference_catalog", side_effect=RuntimeError("boom"))
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "plan_localized_image_assets",
                        return_value=("# Example Paper\n", []),
                    )
                )
                stack.enter_context(
                    patch.object(
                        arxiv_draft,
                        "convert_arxiv_html_to_raw_markdown",
                        return_value="# Example Paper\n",
                    )
                )

                draft = arxiv_draft.build_arxiv_bundle_draft(fetch_result)

            targets = {bundle_file.target_path.as_posix() for bundle_file in draft.source_files}
            self.assertNotIn("source/.atlas_forge/source-references.json", targets)
            self.assertIn("source/original.html", targets)

    def test_local_html_with_arxiv_version_can_use_source_reference_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            html_path.write_text(
                "<!DOCTYPE html><html><body><article class='ltx_document'><h1 class='ltx_title ltx_title_document'>Example</h1></article></body></html>",
                encoding="utf-8",
            )
            fetch_result = HtmlFetchResult(
                input_type="local_html",
                title="Example Paper",
                authors=["Ada Lovelace"],
                year=2026,
                venue="arXiv",
                doi="",
                arxiv_id="2600.00001",
                arxiv_version="2600.00001v1",
                abstract="Abstract body.",
                source_url="https://arxiv.org/abs/2600.00001v1",
                html_url="https://arxiv.org/html/2600.00001v1",
                html_path=str(html_path),
                pdf_url="",
                pdf_path="",
            )
            tarball_path = root / "original-source.tar.gz"
            tarball_path.write_bytes(b"tarball")
            reference_catalog = SourceReferenceCatalog(
                tarball_path=str(tarball_path),
                latex_main_file="main.tex",
                bibliography_entries=[],
            )

            with patch.object(arxiv_draft, "fetch_source_reference_catalog", return_value=reference_catalog) as catalog_mock:
                result = arxiv_draft._maybe_load_source_reference_catalog(fetch_result)

            self.assertIs(result, reference_catalog)
            catalog_mock.assert_called_once()

    def test_maybe_write_reference_resolution_report_matches_against_raw_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)
            target_dir = vault_root / "Atlas" / "raw" / "papers" / "example-paper--2600.00001v1"
            target_dir.mkdir(parents=True, exist_ok=True)
            (target_dir / "example-paper--2600.00001v1.md").write_text(
                dedent(
                    """\
                    ---
                    title: "Example Paper"
                    kind: "raw_paper"
                    note_role: "main"
                    canonical_id: "arxiv:2600.00001"
                    version_id: "2600.00001v1"
                    upstream_url: "https://arxiv.org/abs/2600.00001v1"
                    year: 2026
                    authors:
                      - "Ada Lovelace"
                    ---
                    # Example Paper
                    """
                ),
                encoding="utf-8",
            )

            paper_dir = vault_root / "Atlas" / "raw" / "papers" / "current-paper--2600.00002v1"
            paper_dir.mkdir(parents=True, exist_ok=True)
            (paper_dir / "current-paper--2600.00002v1.md").write_text(
                dedent(
                    """\
                    ---
                    title: "Current Paper"
                    kind: "raw_paper"
                    note_role: "main"
                    canonical_id: "arxiv:2600.00002"
                    version_id: "2600.00002v1"
                    upstream_url: "https://arxiv.org/abs/2600.00002v1"
                    year: 2026
                    authors:
                      - "Ada Lovelace"
                    ---
                    # Current Paper

                    Main cites [2026](./current.references.md#^bib-bib1).
                    """
                ),
                encoding="utf-8",
            )
            (paper_dir / "current.references.md").write_text(
                "## References\n\n- Example Paper (2026). ^bib-bib1\n",
                encoding="utf-8",
            )
            (paper_dir / "current.appendix.md").write_text(
                "Appendix cites [2026](./current.references.md#^bib-bib1).\n",
                encoding="utf-8",
            )
            bundle_dir = root / "bundle"
            sidecar_dir = bundle_dir / "source" / ".atlas_forge"
            sidecar_dir.mkdir(parents=True, exist_ok=True)
            (sidecar_dir / "source-references.json").write_text(
                dedent(
                    """\
                    {
                      "tarball_path": "/tmp/original-source.tar.gz",
                      "latex_main_file": "main.tex",
                      "bibliography_entries": [
                        {
                          "key": "example2026",
                          "raw_text": "Example Paper 2026 https://arxiv.org/abs/2600.00001",
                          "title": "Example Paper",
                          "authors": ["Ada Lovelace"],
                          "year": 2026,
                          "arxiv_id": "2600.00001",
                          "urls": ["https://arxiv.org/abs/2600.00001"],
                          "canonical_url": "https://arxiv.org/abs/2600.00001",
                          "rendered_anchor": "bib-bib1",
                          "rendered_text": "Example Paper (2026).",
                          "target_kind": "paper"
                        }
                      ]
                    }
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "manifest.json").write_text(
                '{"kind":"arxiv","canonical_id":"arxiv:2600.00002","source_url":"https://arxiv.org/abs/2600.00002v1"}',
                encoding="utf-8",
            )

            arxiv_ingest._maybe_write_reference_resolution_report(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
                published_dir=paper_dir,
            )

            source_references_text = (sidecar_dir / "source-references.json").read_text(encoding="utf-8")
            self.assertIn('"exact_matches": 1', source_references_text)
            self.assertIn('"matched_by": "arxiv_id"', source_references_text)
            self.assertIn('"resolved_canonical_id": "arxiv:2600.00001"', source_references_text)
            published_source_references_text = (paper_dir / ".atlas_forge" / "source-references.json").read_text(encoding="utf-8")
            self.assertIn('"matched_by": "arxiv_id"', published_source_references_text)
            self.assertIn('"resolved_canonical_id": "arxiv:2600.00001"', published_source_references_text)
            main_text = (paper_dir / "current-paper--2600.00002v1.md").read_text(encoding="utf-8")
            self.assertIn("[2026](../example-paper--2600.00001v1/example-paper--2600.00001v1.md)", main_text)
            references_text = (paper_dir / "current.references.md").read_text(encoding="utf-8")
            self.assertIn("[Local note](../example-paper--2600.00001v1/example-paper--2600.00001v1.md)", references_text)
            appendix_text = (paper_dir / "current.appendix.md").read_text(encoding="utf-8")
            self.assertIn("[2026](../example-paper--2600.00001v1/example-paper--2600.00001v1.md)", appendix_text)
            relation_index_path = vault_root / "Atlas" / "raw" / ".atlas_forge" / "relation-index.json"
            relation_index_text = relation_index_path.read_text(encoding="utf-8")
            self.assertIn('"arxiv:2600.00001"', relation_index_text)
            self.assertIn('"note_path": "Atlas/raw/papers/current-paper--2600.00002v1/current-paper--2600.00002v1.md"', relation_index_text)
            self.assertIn('"title": "Current Paper"', relation_index_text)
            self.assertIn('"target_title": "Example Paper"', relation_index_text)
            self.assertNotIn('"source_key"', relation_index_text)
            self.assertFalse((sidecar_dir / "reference-resolution-report.json").exists())
            self.assertFalse((sidecar_dir / "reference-alignment-report.json").exists())

            arxiv_ingest._maybe_write_reference_resolution_report(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
                published_dir=paper_dir,
            )
            relation_index_text = relation_index_path.read_text(encoding="utf-8")
            self.assertEqual(relation_index_text.count('"source": "arxiv:2600.00002"'), 1)

    def test_backfill_rewrites_older_published_notes_after_new_target_arrives(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            vault_root = root / "vault"
            (vault_root / ".obsidian").mkdir(parents=True, exist_ok=True)

            old_dir = vault_root / "Atlas" / "raw" / "papers" / "old-paper--2600.00009v1"
            old_dir.mkdir(parents=True, exist_ok=True)
            (old_dir / "old-paper--2600.00009v1.md").write_text(
                dedent(
                    """\
                    ---
                    title: "Old Paper"
                    kind: "raw_paper"
                    canonical_id: "arxiv:2600.00009"
                    version_id: "2600.00009v1"
                    upstream_url: "https://arxiv.org/abs/2600.00009v1"
                    year: 2026
                    authors:
                      - "Ada Lovelace"
                    ---
                    # Old Paper

                    Prior work (Author, [2026](./old.references.md#^bib-target)).
                    """
                ),
                encoding="utf-8",
            )
            (old_dir / "old.references.md").write_text(
                "## References\n\n- Current Paper (2026). ^bib-target\n",
                encoding="utf-8",
            )
            (old_dir / ".atlas_forge").mkdir(parents=True, exist_ok=True)
            (old_dir / ".atlas_forge" / "source-references.json").write_text(
                dedent(
                    """\
                    {
                      "tarball_path": "/tmp/original-source.tar.gz",
                      "latex_main_file": "main.tex",
                      "bibliography_entries": [
                        {
                          "key": "current2026",
                          "raw_text": "Current Paper 2026 https://arxiv.org/abs/2600.00002",
                          "title": "Current Paper",
                          "authors": ["Grace Hopper"],
                          "year": 2026,
                          "arxiv_id": "2600.00002",
                          "rendered_anchor": "bib-target",
                          "rendered_text": "Current Paper (2026).",
                          "target_kind": "paper"
                        }
                      ]
                    }
                    """
                ),
                encoding="utf-8",
            )

            current_dir = vault_root / "Atlas" / "raw" / "papers" / "current-paper--2600.00002v1"
            current_dir.mkdir(parents=True, exist_ok=True)
            (current_dir / "current-paper--2600.00002v1.md").write_text(
                dedent(
                    """\
                    ---
                    title: "Current Paper"
                    kind: "raw_paper"
                    canonical_id: "arxiv:2600.00002"
                    version_id: "2600.00002v1"
                    upstream_url: "https://arxiv.org/abs/2600.00002v1"
                    year: 2026
                    authors:
                      - "Grace Hopper"
                    ---
                    # Current Paper
                    """
                ),
                encoding="utf-8",
            )
            (current_dir / "current.references.md").write_text("## References\n", encoding="utf-8")
            (current_dir / ".atlas_forge").mkdir(parents=True, exist_ok=True)

            bundle_dir = root / "bundle"
            sidecar_dir = bundle_dir / "source" / ".atlas_forge"
            sidecar_dir.mkdir(parents=True, exist_ok=True)
            (sidecar_dir / "source-references.json").write_text(
                dedent(
                    """\
                    {
                      "tarball_path": "/tmp/original-source.tar.gz",
                      "latex_main_file": "main.tex",
                      "bibliography_entries": []
                    }
                    """
                ),
                encoding="utf-8",
            )
            (bundle_dir / "manifest.json").write_text(
                '{"kind":"arxiv","canonical_id":"arxiv:2600.00002","source_url":"https://arxiv.org/abs/2600.00002v1"}',
                encoding="utf-8",
            )

            arxiv_ingest._maybe_write_reference_resolution_report(
                bundle_dir=bundle_dir,
                vault_root=vault_root,
                raw_root="Atlas/raw/papers",
                published_dir=current_dir,
            )

            old_main = (old_dir / "old-paper--2600.00009v1.md").read_text(encoding="utf-8")
            old_refs = (old_dir / "old.references.md").read_text(encoding="utf-8")
            self.assertIn("[2026](../current-paper--2600.00002v1/current-paper--2600.00002v1.md)", old_main)
            self.assertIn("[Local note](../current-paper--2600.00002v1/current-paper--2600.00002v1.md)", old_refs)

    def test_local_html_bundle_writes_object_needs_under_atlas_forge(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "needs.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Needs Bundle Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                        <figure id="S1.T1" class="ltx_table">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Broken.</figcaption>
                          <div>pseudo table</div>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            object_needs_path = bundle_dir / "source" / ".atlas_forge" / "object-needs.json"
            self.assertTrue(object_needs_path.exists())
            object_needs = object_needs_path.read_text(encoding="utf-8")
            self.assertIn('"pseudo-table"', object_needs)

            fetch_trace = (bundle_dir / "source" / "fetch.json").read_text(encoding="utf-8")
            self.assertNotIn('"object_needs"', fetch_trace)
            self.assertNotIn('"source_evidence"', fetch_trace)

    def test_fetch_trace_stays_fetch_layer_even_when_source_evidence_exists(self) -> None:
        fetch_result = HtmlFetchResult(
            input_type="arxiv_html",
            title="Example",
            authors=["A"],
            year=2026,
            venue="arXiv",
            doi="",
            arxiv_id="2600.00001",
            arxiv_version="2600.00001v1",
            abstract="Abstract",
            source_url="https://arxiv.org/abs/2600.00001v1",
            html_url="https://arxiv.org/html/2600.00001v1",
            html_path="/tmp/original.html",
            pdf_url="https://arxiv.org/pdf/2600.00001v1.pdf",
            pdf_path="/tmp/original.pdf",
        )

        trace = arxiv_draft._build_fetch_trace(fetch_result)
        self.assertEqual(trace["input_type"], "arxiv_html")
        self.assertNotIn("object_needs", trace)
        self.assertNotIn("source_evidence", trace)
        self.assertNotIn("source_evidence_active", trace)
        self.assertNotIn("source_evidence_reason", trace)

    def test_bibliography_omits_reverse_cited_by_noise_and_keeps_reference_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "sample.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head>
                    <meta charset="utf-8"/>
                    <title>Bibliography Sample</title>
                    </head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Bibliography Sample</h1>
                      <section class="ltx_bibliography" id="bib.sec">
                        <h2 class="ltx_title ltx_title_bibliography">References</h2>
                        <ul class="ltx_biblist">
                          <li class="ltx_bibitem" id="bib.bib1">
                            <span class="ltx_bibblock">Author. Title.</span>
                            <span class="ltx_bibblock">Cited by: <a class="ltx_ref" href="#S1">§1</a></span>
                          </li>
                        </ul>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            with patch("builtins.print") as print_mock:
                exit_code = main(
                    [
                        "ingest",
                        str(html_path),
                        "--output-root",
                        str(root / "bundles"),
                        "--work-root",
                        str(root / "work"),
                        "--no-obsidian-publish",
                    ]
                )

            self.assertEqual(exit_code, 0)
            bundle_dir = Path(print_mock.call_args.args[0])
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("## References", markdown)
            self.assertIn("- Author. Title. ^bib-1", markdown)
            self.assertNotIn("Cited by:", markdown)

    def test_listing_with_algorithm_caption_renders_as_live_algorithm_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "algorithm.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Algorithm Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Method</h2>
                        <p class="ltx_p" id="alg.cap"><strong>Algorithm 1</strong> Curriculum Learning for Skill0</p>
                        <div class="ltx_listing" id="alg.body">
                          <div class="ltx_listingline">1: Initialize policy</div>
                          <div class="ltx_listingline">2: <strong>for</strong> step t=1,\\ldots,T <strong>do</strong></div>
                        </div>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            with patch("builtins.print") as print_mock:
                exit_code = main(
                    [
                        "ingest",
                        str(html_path),
                        "--output-root",
                        str(root / "bundles"),
                        "--work-root",
                        str(root / "work"),
                        "--no-obsidian-publish",
                    ]
                )

            self.assertEqual(exit_code, 0)
            bundle_dir = Path(print_mock.call_args.args[0])
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("**Algorithm 1.** Curriculum Learning for Skill0 ^alg-1", markdown)
            self.assertIn("`1:` Initialize policy", markdown)
            self.assertIn("`2:` **for** step t=1,\\ldots,T **do**", markdown)
            self.assertNotIn("```text", markdown)

    def test_algorithm_indentation_is_preserved_for_live_listing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "algorithm-indent.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Algorithm Indent Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Method</h2>
                        <p class="ltx_p" id="alg.cap2"><strong>Algorithm 2</strong> Nested Loop</p>
                        <div class="ltx_listing" id="alg.body2">
                          <div class="ltx_listingline">1: outer loop</div>
                          <div class="ltx_listingline">2:     inner loop</div>
                        </div>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("`1:` outer loop", markdown)
            self.assertIn("`2:`     inner loop", markdown)

    def test_ingest_html_dispatches_from_real_sys_argv_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            sample_dir = root / "sample"
            sample_dir.mkdir(parents=True, exist_ok=True)
            html_path = sample_dir / "sample.html"
            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head>
                    <meta charset="utf-8"/>
                    <title>Dispatch Sample</title>
                    <base href="https://arxiv.org/html/9999.00002v1/"/>
                    </head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Dispatch Sample</h1>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "atlas_forge",
                        "ingest",
                        str(html_path),
                        "--output-root",
                        str(root / "bundles"),
                        "--work-root",
                        str(root / "work"),
                        "--no-obsidian-publish",
                    ],
                ),
                patch("builtins.print") as print_mock,
            ):
                exit_code = main()

            self.assertEqual(exit_code, 0)
            print_mock.assert_called_once()

    def test_placeholder_image_alt_is_replaced_by_caption_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "placeholder-alt.html"
            image_path = root / "x1.png"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Alt Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                        <figure class="ltx_figure" id="S1.F1">
                          <img alt="Refer to caption" src="x1.png"/>
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 1: </span>Comparison of training dynamics.</figcaption>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )
            image_path.write_bytes(b"fake-png")

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("![Comparison of training dynamics.](assets/images/x1.png)", markdown)
            self.assertNotIn("![Refer to caption]", markdown)

    def test_caption_derived_alt_drops_tag_and_citation_noise(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "caption-alt-noise.html"
            image_path = root / "x1.png"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Alt Noise Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                        <figure class="ltx_figure" id="S1.F1">
                          <img alt="Refer to caption" src="x1.png"/>
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 1: </span>Performance on ALFWorld validation set <cite class="ltx_cite">(Shridhar et al., <a class="ltx_ref" href="#bib.bib1">2020</a>)</cite>.</figcaption>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )
            image_path.write_bytes(b"fake-png")

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("![Performance on ALFWorld validation set.](assets/images/x1.png)", markdown)
            self.assertNotIn("Shridhar", markdown.splitlines()[4])

    def test_panel_figures_render_as_separate_numbered_objects(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "panel-figures.html"
            image3 = root / "x3.png"
            image4 = root / "x4.png"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Panel Figure Sample</h1>
                      <section class="ltx_section" id="S4">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">4 </span>Experiment</h2>
                        <div class="ltx_para">
                          <p class="ltx_p">As illustrated in Figure <a class="ltx_ref" href="#S4.F4">4</a> and <a class="ltx_ref" href="#S4.F4">4</a>.</p>
                        </div>
                        <figure id="S4.F4" class="ltx_figure">
                          <div class="ltx_flex_figure">
                            <div class="ltx_flex_cell ltx_flex_size_2">
                              <figure id="S4.F4.1" class="ltx_figure ltx_figure_panel ltx_minipage">
                                <img src="x3.png" alt="Refer to caption"/>
                                <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 3: </span>Comparison on 3B.</figcaption>
                              </figure>
                            </div>
                            <div class="ltx_flex_cell ltx_flex_size_2">
                              <figure id="S4.F4.2" class="ltx_figure ltx_figure_panel ltx_minipage">
                                <img src="x4.png" alt="Refer to caption"/>
                                <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 4: </span>Comparison on 7B.</figcaption>
                              </figure>
                            </div>
                          </div>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )
            image3.write_bytes(b"fake-png-3")
            image4.write_bytes(b"fake-png-4")

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("Figure 3: Comparison on 3B.", markdown)
            self.assertIn("Figure 4: Comparison on 7B.", markdown)
            self.assertIn("![Comparison on 3B.](assets/images/x3.png)", markdown)
            self.assertIn("![Comparison on 7B.](assets/images/x4.png)", markdown)
            self.assertEqual(markdown.count("Figure 3:"), 1)
            self.assertEqual(markdown.count("Figure 4:"), 1)

    def test_panel_tables_render_as_separate_numbered_objects(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "panel-tables.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Panel Table Sample</h1>
                      <section class="ltx_section" id="S4">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">4 </span>Experiment</h2>
                        <figure id="S4.T3" class="ltx_table">
                          <div class="ltx_flex_figure ltx_flex_table">
                            <div class="ltx_flex_cell ltx_flex_size_2">
                              <figure id="S4.T3.6" class="ltx_figure ltx_figure_panel ltx_minipage">
                                <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Table 2: </span>Ablations on ALFWorld.</figcaption>
                                <table><tbody><tr><th>Method</th><th>Score</th></tr><tr><td>A</td><td>87.9</td></tr></tbody></table>
                              </figure>
                            </div>
                            <div class="ltx_flex_cell ltx_flex_size_2">
                              <figure id="S4.T3.9" class="ltx_figure ltx_figure_panel ltx_minipage">
                                <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Table 3: </span>Impact of validation interval.</figcaption>
                                <table><tbody><tr><th>d</th><th>Score</th></tr><tr><td>10</td><td>48.9</td></tr></tbody></table>
                              </figure>
                            </div>
                          </div>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("Table 2: Ablations on ALFWorld.", markdown)
            self.assertIn("Table 3: Impact of validation interval.", markdown)
            self.assertEqual(markdown.count("Table 2:"), 1)
            self.assertEqual(markdown.count("Table 3:"), 1)
            self.assertIn("<table>", markdown)
            self.assertIn("<td>A</td><td>87.9</td>", markdown)
            self.assertIn("<td>10</td><td>48.9</td>", markdown)

    def test_panel_references_are_rewritten_to_child_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "panel-refs.html"
            image3 = root / "x3.png"
            image4 = root / "x4.png"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Panel Reference Sample</h1>
                      <section class="ltx_section" id="S4">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">4 </span>Experiment</h2>
                        <div class="ltx_para">
                          <p class="ltx_p">As illustrated in Figure <a class="ltx_ref" href="#S4.F4">4</a> and <a class="ltx_ref" href="#S4.F4">4</a>.</p>
                        </div>
                        <figure id="S4.F4" class="ltx_figure">
                          <div class="ltx_flex_figure">
                            <div class="ltx_flex_cell ltx_flex_size_2">
                              <figure id="S4.F4.1" class="ltx_figure ltx_figure_panel ltx_minipage">
                                <img src="x3.png" alt="Refer to caption"/>
                                <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 3: </span>Comparison on 3B.</figcaption>
                              </figure>
                            </div>
                            <div class="ltx_flex_cell ltx_flex_size_2">
                              <figure id="S4.F4.2" class="ltx_figure ltx_figure_panel ltx_minipage">
                                <img src="x4.png" alt="Refer to caption"/>
                                <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 4: </span>Comparison on 7B.</figcaption>
                              </figure>
                            </div>
                          </div>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )
            image3.write_bytes(b"fake-png-3")
            image4.write_bytes(b"fake-png-4")

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("Figure [3](#^fig-3) and [4](#^fig-4).", markdown)

    def test_source_panel_reference_prefers_matching_ref_count_over_single_ref_paragraph(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Source Panel Reference Sample</h1>
              <section class="ltx_section" id="S4">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">4 </span>Experiment</h2>
                <div class="ltx_para">
                  <p class="ltx_p">Figure <a class="ltx_ref" href="#S4.F4">4</a> and <a class="ltx_ref" href="#S4.F4">4</a> summarize the same trend.</p>
                </div>
                <figure id="S4.F4" class="ltx_figure">
                  <div class="ltx_flex_figure">
                    <div class="ltx_flex_cell ltx_flex_size_2">
                      <figure id="S4.F4.1" class="ltx_figure ltx_figure_panel ltx_minipage">
                        <img src="x3.png" alt="Refer to caption"/>
                        <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 3: </span>Comparison on 3B.</figcaption>
                      </figure>
                    </div>
                    <div class="ltx_flex_cell ltx_flex_size_2">
                      <figure id="S4.F4.2" class="ltx_figure ltx_figure_panel ltx_minipage">
                        <img src="x4.png" alt="Refer to caption"/>
                        <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 4: </span>Comparison on 7B.</figcaption>
                      </figure>
                    </div>
                  </div>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )

        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[
                SourceObject(kind="fig", label="fig:three", number="3", caption="Comparison on 3B."),
                SourceObject(kind="fig", label="fig:four", number="4", caption="Comparison on 7B."),
            ],
            reference_paragraphs=[
                SourceReferenceParagraph(
                    text="Figure 4 summarizes the same trend.",
                    refs=["fig:four"],
                ),
                SourceReferenceParagraph(
                    text="Figure 3 and Figure 4 summarize the same trend.",
                    refs=["fig:three", "fig:four"],
                ),
            ],
            panel_groups=[
                SourcePanelGroup(
                    kind="fig",
                    child_labels=["fig:three", "fig:four"],
                    child_numbers=["1", "2"],
                    child_captions=["Comparison on 3B.", "Comparison on 7B."],
                )
            ],
        )

        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)
        self.assertIn("Figure [3](#^fig-3) and [4](#^fig-4) summarize the same trend.", markdown)

    def test_strict_panel_rewrite_does_not_guess_from_suffix_when_source_is_inconclusive(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Strict Panel Ref Sample</h1>
              <section class="ltx_section" id="S4">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">4 </span>Experiment</h2>
                <div class="ltx_para">
                  <p class="ltx_p">Training dynamics in Figure <a class="ltx_ref" href="#S4.F8">8</a> (a) show early instability.</p>
                </div>
                <figure id="S4.F8" class="ltx_figure">
                  <div class="ltx_flex_figure">
                    <figure id="S4.F8.1" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 7: </span>A.</figcaption></figure>
                    <figure id="S4.F8.2" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 8: </span>B.</figcaption></figure>
                  </div>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[],
            reference_paragraphs=[],
            panel_groups=[],
        )
        markdown = convert_arxiv_html_to_raw_markdown(
            html,
            source_evidence=evidence,
            strict_panel_reference_rewrite=True,
        )
        self.assertIn("Figure [8](#^s4-f8) (a) show early instability.", markdown)

    def test_strict_panel_rewrite_applies_only_to_marked_parent_ids(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Selective Strict Panel Sample</h1>
              <section class="ltx_section" id="S4">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">4 </span>Experiment</h2>
                <div class="ltx_para">
                  <p class="ltx_p">See Figure <a class="ltx_ref" href="#S4.F4">4</a> and Figure <a class="ltx_ref" href="#S4.F8">8</a> (a).</p>
                </div>
                <figure id="S4.F4" class="ltx_figure">
                  <div class="ltx_flex_figure">
                    <figure id="S4.F4.1" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 3: </span>A.</figcaption></figure>
                    <figure id="S4.F4.2" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 4: </span>B.</figcaption></figure>
                  </div>
                </figure>
                <figure id="S4.F8" class="ltx_figure">
                  <div class="ltx_flex_figure">
                    <figure id="S4.F8.1" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 7: </span>C.</figcaption></figure>
                    <figure id="S4.F8.2" class="ltx_figure ltx_figure_panel"><figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 8: </span>D.</figcaption></figure>
                  </div>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[],
            reference_paragraphs=[],
            panel_groups=[],
        )
        markdown = convert_arxiv_html_to_raw_markdown(
            html,
            source_evidence=evidence,
            strict_panel_reference_rewrite=True,
            object_needs=ObjectNeeds(
                source_required=True,
                reasons=["panel-parent-reference"],
                strict_panel_rewrite=True,
                panel_parent_ids=["S4.F8"],
            ),
        )
        self.assertIn("Figure [4](#^fig-4)", markdown)
        self.assertIn("Figure [8](#^s4-f8) (a)", markdown)

    def test_source_algorithm_restores_require_and_ensure_lines(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Algorithm Source Sample</h1>
              <section class="ltx_section" id="S3">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">3 </span>Method</h2>
                <figure id="S3.alg" class="ltx_float_algorithm">
                  <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_float">Algorithm 1</span> Curriculum Learning for Skill0</figcaption>
                  <div class="ltx_listing">
                    <div class="ltx_listingline">1: Initial policy</div>
                  </div>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[SourceObject(kind="alg", label="algorithm", number="1", caption="Curriculum Learning for Skill0")],
            reference_paragraphs=[],
            panel_groups=[],
            algorithms=[
                SourceAlgorithm(
                    label="algorithm",
                    number="1",
                    caption="Curriculum Learning for Skill0",
                    require="Initial policy $\\pi_{\\theta}$; reference model $\\pi_{\\text{ref}}$",
                    ensure="Trained policy $\\pi_{\\theta}$",
                    steps=["$M \\leftarrow [N, 0]$", "for stage $s=1,\\ldots,N_S$ do", "end for"],
                )
            ],
        )
        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)
        self.assertIn("Require: Initial policy $\\pi_{\\theta}$; reference model $\\pi_{\\text{ref}}$", markdown)
        self.assertIn("Ensure: Trained policy $\\pi_{\\theta}$", markdown)
        self.assertIn("`1:` $M \\leftarrow [N, 0]$", markdown)

    def test_source_figure_text_block_is_rendered_for_foreignobject_figures(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Figure Text Source Sample</h1>
              <section class="ltx_section" id="A5">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">A5 </span>Appendix</h2>
                <figure id="A5.F11" class="ltx_figure">
                  <svg><foreignObject><span class="ltx_p">HTML only keeps this in SVG.</span></foreignObject></svg>
                  <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 11: </span>Prompt template used by Skill0 for ALFWorld.</figcaption>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[SourceObject(kind="fig", label="fig:prompt_alfworld", number="11", caption="Prompt template used by Skill0 for ALFWorld.")],
            reference_paragraphs=[],
            panel_groups=[],
            figure_text_blocks=[
                SourceFigureTextBlock(
                    label="fig:prompt_alfworld",
                    number="11",
                    title="Prompt of Skill0 on ALFWorld",
                    lines=["You are an expert agent operating in the ALFRED embodied Environment.", "- Past observations are already provided."],
                )
            ],
        )
        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)
        self.assertIn("**Prompt of Skill0 on ALFWorld**", markdown)
        self.assertIn("You are an expert agent operating in the ALFRED embodied Environment.", markdown)
        self.assertIn("- Past observations are already provided.", markdown)

    def test_source_table_is_used_when_html_has_no_native_table(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Source Table Sample</h1>
              <section class="ltx_section" id="S2">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">2 </span>Benchmark</h2>
                <figure id="S2.T1" class="ltx_table">
                  <div class="ltx_p">Pseudo table grid only.</div>
                  <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Illustrative benchmark example.</figcaption>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[SourceObject(kind="tbl", label="tab:benchmark_example", number="1", caption="Illustrative benchmark example.")],
            reference_paragraphs=[],
            panel_groups=[],
            tables=[
                SourceTable(
                    label="tab:benchmark_example",
                    number="1",
                    caption="Illustrative benchmark example.",
                    html="<table><tr><th>Type</th><th>Name</th></tr><tr><td>Ground truth</td><td><code>speech-to-text</code></td></tr></table>",
                )
            ],
        )
        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)
        self.assertIn("<table><tr><th>Type</th><th>Name</th></tr><tr><td>Ground truth</td><td><code>speech-to-text</code></td></tr></table>", markdown)

    def test_source_table_renderer_prefers_structured_rows_over_html_string(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Source Table IR Sample</h1>
              <section class="ltx_section" id="S2">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">2 </span>Benchmark</h2>
                <figure id="S2.T1" class="ltx_table">
                  <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Illustrative benchmark example.</figcaption>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[SourceObject(kind="tbl", label="tab:benchmark_example", number="1", caption="Illustrative benchmark example.")],
            reference_paragraphs=[],
            panel_groups=[],
            tables=[
                SourceTable(
                    label="tab:benchmark_example",
                    number="1",
                    caption="Illustrative benchmark example.",
                    html="<table><tr><td>wrong</td></tr></table>",
                    header_rows=[
                        SourceTableRow(
                            header=True,
                            cells=[
                                SourceTableCell(html="Type", header=True),
                                SourceTableCell(html="Name", header=True),
                            ],
                        )
                    ],
                    body_rows=[
                        SourceTableRow(
                            header=False,
                            cells=[
                                SourceTableCell(html="Ground truth", header=False),
                                SourceTableCell(html="<code>speech-to-text</code>", header=False),
                            ],
                        )
                    ],
                )
            ],
        )
        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)
        self.assertIn("<thead><tr><th>Type</th><th>Name</th></tr></thead><tbody><tr><td>Ground truth</td><td><code>speech-to-text</code></td></tr></tbody>", markdown)
        self.assertNotIn(">wrong<", markdown)

    def test_native_html_table_is_preferred_over_source_table_when_available(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head><meta charset="utf-8"/></head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Source Preferred Table Sample</h1>
              <section class="ltx_section" id="S2">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">2 </span>Benchmark</h2>
                <figure id="S2.T1" class="ltx_table">
                  <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Illustrative benchmark example.</figcaption>
                  <table><tbody><tr><td>html-only</td></tr></tbody></table>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )
        evidence = SourceEvidence(
            tarball_path="/tmp/original-source.tar.gz",
            latex_main_file="main.tex",
            objects=[SourceObject(kind="tbl", label="tab:benchmark_example", number="1", caption="Illustrative benchmark example.")],
            reference_paragraphs=[],
            panel_groups=[],
            tables=[
                SourceTable(
                    label="tab:benchmark_example",
                    number="1",
                    caption="Illustrative benchmark example.",
                    html="<table><tr><th>Type</th><th>Name</th></tr><tr><td>Ground truth</td><td><code>speech-to-text</code></td></tr></table>",
                )
            ],
        )
        markdown = convert_arxiv_html_to_raw_markdown(html, source_evidence=evidence)
        self.assertIn("<table><thead><tr><th>html-only</th></tr></thead></table>", markdown)
        self.assertNotIn("speech-to-text", markdown)

    def test_semantic_style_preserves_bold_and_underline_meaning(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "styled-caption.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Styled Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption">
                            <span class="ltx_tag ltx_tag_table">Table 1: </span>
                            <span class="ltx_text ltx_font_bold" style="--ltx-bg-color:#FCECC4;">Best</span>
                            and
                            <span class="ltx_text" style="--ltx-bg-color:#DFEBFD;"><span class="ltx_text ltx_framed ltx_framed_underline">second-best</span></span>
                            are highlighted.
                          </figcaption>
                          <table><tbody><tr><td>A</td></tr></tbody></table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn('<span style="background-color: #FCECC4;"><strong>Best</strong></span>', markdown)
            self.assertIn('<span style="background-color: #DFEBFD;"><u>second-best</u></span>', markdown)

    def test_table_html_is_sanitized_of_noisy_ids_and_classes(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-noise.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Table Noise Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Scores.</figcaption>
                          <table id="tbl.1" class="ltx_tabular noisy-class">
                            <tbody class="ltx_tbody">
                              <tr id="row.1" class="ltx_tr"><th id="h1" class="ltx_td ltx_th">Method</th><th id="h2" class="ltx_td ltx_th">Score</th></tr>
                              <tr id="row.2" class="ltx_tr"><td id="c1" class="ltx_td"><span id="best" class="ltx_text ltx_font_bold" style="--ltx-bg-color:#FCECC4;">Best</span></td><td id="c2" class="ltx_td">87.9</td></tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("<table>", markdown)
            self.assertNotIn('id="tbl.1"', markdown)
            self.assertNotIn('class="ltx_tabular noisy-class"', markdown)
            self.assertNotIn('id="row.2"', markdown)
            self.assertIn('<span style="background-color: #FCECC4;"><strong>Best</strong></span>', markdown)

    def test_native_html_table_preserves_semantic_cell_background_styles(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-cell-style.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Cell Style Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Scores.</figcaption>
                          <table>
                            <tbody>
                              <tr><th>Method</th><th>Score</th></tr>
                              <tr><td>Base</td><td class="ltx_td ltx_align_center ltx_align_top" style="--ltx-bg-color:#FCECC4;">0.15</td></tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn('style="background-color: #FCECC4; text-align: center;"', markdown)
            self.assertNotIn('<span style="background-color: #FCECC4;">0.15</span>', markdown)

    def test_native_html_table_preserves_semantic_text_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-align-style.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Cell Align Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Scores.</figcaption>
                          <table>
                            <tbody>
                              <tr><th>Method</th><th>Score</th></tr>
                              <tr><td class="ltx_td ltx_align_right ltx_align_middle">Base</td><td>0.15</td></tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn('style="text-align: right;"', markdown)

    def test_native_html_table_math_does_not_duplicate_visible_symbol_and_tex(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-header-math.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Header Math Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Scores.</figcaption>
                          <table>
                            <tbody>
                              <tr>
                                <td class="ltx_td ltx_align_center ltx_align_top"><span class="ltx_text ltx_font_bold">Avg<math><semantics><mo>↑</mo><annotation encoding="application/x-tex">\\uparrow</annotation></semantics></math></span></td>
                                <td class="ltx_td ltx_align_center ltx_align_top"><span class="ltx_text ltx_font_bold">Cost<math><semantics><mo>↓</mo><annotation encoding="application/x-tex">\\downarrow</annotation></semantics></math></span></td>
                              </tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("Avg↑", markdown)
            self.assertIn("Cost↓", markdown)
            self.assertNotIn("Avg↑ \\uparrow", markdown)
            self.assertNotIn("Cost↓ \\downarrow", markdown)

    def test_native_html_table_promotes_header_rows_to_thead_and_th(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-head-promotion.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Header Promotion Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Scores.</figcaption>
                          <table>
                            <tbody>
                              <tr>
                                <td class="ltx_td ltx_th ltx_align_center" colspan="2"><span class="ltx_text ltx_font_bold">Group A</span></td>
                              </tr>
                              <tr>
                                <td class="ltx_td ltx_th">Method</td>
                                <td class="ltx_td ltx_th">Score</td>
                              </tr>
                              <tr>
                                <td>Base</td>
                                <td>0.15</td>
                              </tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("<thead>", markdown)
            self.assertIn("<th colspan=\"2\" style=\"text-align: center;\"><strong>Group A</strong></th>", markdown)
            self.assertIn("<th>Method</th><th>Score</th>", markdown)
            self.assertIn("<tbody>", markdown)

    def test_native_html_table_promotes_header_like_td_rows_without_ltx_th_class(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-head-promotion-realistic.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Header Promotion Realistic Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Scores.</figcaption>
                          <table>
                            <tbody>
                              <tr>
                                <td colspan="2" class="ltx_td ltx_align_center"><strong>Group A</strong></td>
                              </tr>
                              <tr>
                                <td class="ltx_td ltx_align_center"><strong>Method</strong></td>
                                <td class="ltx_td ltx_align_center"><strong>Score</strong></td>
                              </tr>
                              <tr>
                                <th class="ltx_th">Zero-Shot</th>
                                <td>0.15</td>
                              </tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("<thead>", markdown)
            self.assertIn("<th colspan=\"2\" style=\"text-align: center;\"><strong>Group A</strong></th>", markdown)
            self.assertIn("<th style=\"text-align: center;\"><strong>Method</strong></th><th style=\"text-align: center;\"><strong>Score</strong></th>", markdown)

    def test_table_inline_citations_keep_word_spacing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-cite-spacing.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Table Citation Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Scores.</figcaption>
                          <table>
                            <tbody>
                              <tr><th>Method</th><th>Score</th></tr>
                              <tr><th>Bai <cite class="ltx_cite">(et al., <a class="ltx_ref" href="#bib.bib1">2023</a>)</cite></th><td>33.4</td></tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("Bai (et al., 2023)", markdown)
            self.assertNotIn("Baiet al.", markdown)

    def test_table_math_does_not_duplicate_visible_and_tex_forms(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-math.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Table Math Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Math.</figcaption>
                          <table>
                            <thead>
                              <tr>
                                <th>d <math><semantics><mi>d</mi><annotation encoding="application/x-tex">d</annotation></semantics></math></th>
                                <th>w/ <math><semantics><mi>𝒮</mi><annotation encoding="application/x-tex">\\mathcal{S}</annotation></semantics></math></th>
                                <th><math><semantics><mo>Δ</mo><annotation encoding="application/x-tex">\\Delta</annotation></semantics></math></th>
                              </tr>
                            </thead>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertNotIn(">d d<", markdown)
            self.assertNotIn("𝒮 \\mathcal{S}", markdown)
            self.assertNotIn("Δ \\Delta", markdown)
            self.assertIn("$d$", markdown)
            self.assertIn("$\\mathcal{S}$", markdown)
            self.assertIn("$\\Delta$", markdown)

    def test_table_sanitizer_compacts_nested_same_style_spans(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-nested-style.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Nested Style Table Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Ablation.</figcaption>
                          <table>
                            <thead>
                              <tr>
                                <th>Method</th>
                                <th>w/ <math><semantics><mi>𝒮</mi><annotation encoding="application/x-tex">\\mathcal{S}</annotation></semantics></math></th>
                                <th>w/o <math><semantics><mi>𝒮</mi><annotation encoding="application/x-tex">\\mathcal{S}</annotation></semantics></math></th>
                                <th><math><semantics><mo>Δ</mo><annotation encoding="application/x-tex">\\Delta</annotation></semantics></math></th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <th><span class="ltx_text ltx_font_typewriter" style="--ltx-bg-color:#F2F2F2;">Filter<span class="ltx_text" style="--ltx-bg-color:#F2F2F2;"> &amp; </span>Rank<span class="ltx_text" style="--ltx-bg-color:#F2F2F2;"> &amp; </span>Select</span></th>
                                <td><span class="ltx_text" style="--ltx-bg-color:#F2F2F2;">86.3</span></td>
                                <td><span class="ltx_text" style="--ltx-bg-color:#F2F2F2;">87.9</span></td>
                                <td><math><semantics><mo>↑</mo><annotation encoding="application/x-tex">\\uparrow</annotation></semantics></math><span class="ltx_text" style="--ltx-fg-color:#008000;--ltx-bg-color:#F2F2F2;">1.6</span></td>
                              </tr>
                            </tbody>
                          </table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn('<span style="background-color: #F2F2F2;"><code>Filter &amp; Rank &amp; Select</code></span>', markdown)
            self.assertNotIn('<code>Filter<span style="background-color: #F2F2F2;">&amp;</span>Rank', markdown)
            self.assertNotIn("𝒮 \\mathcal{S}", markdown)
            self.assertNotIn("Δ \\Delta", markdown)
            self.assertIn("$\\uparrow$", markdown)

    def test_table_code_spans_escape_angle_brackets_in_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "table-angle-brackets.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Table Angle Brackets Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Results</h2>
                        <figure class="ltx_table" id="S1.T1">
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Prompt.</figcaption>
                          <table><tbody><tr><td>Skill name: <span class="ltx_text ltx_font_typewriter">&lt;name&gt;</span></td></tr></tbody></table>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("Skill name: <code>&lt;name&gt;</code>", markdown)
            self.assertNotIn("</name>", markdown)

    def test_table_figure_without_caption_does_not_emit_table_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "appendix-prompt-table.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Prompt Appendix Sample</h1>
                      <section class="ltx_appendix" id="A1">
                        <h2 class="ltx_title ltx_title_appendix"><span class="ltx_tag ltx_tag_appendix">Appendix A </span>Prompts</h2>
                        <section class="ltx_subsection" id="A1.SS3">
                          <h3 class="ltx_title ltx_title_subsection"><span class="ltx_tag ltx_tag_subsection">A.3 </span>Cold-start Trajectory Generation Prompts</h3>
                          <figure class="ltx_table" id="A1.SS3.6">
                            <table class="ltx_tabular">
                              <tr><th>Prompt C.2</th></tr>
                              <tr><td>Generate a complete trajectory.</td></tr>
                            </table>
                          </figure>
                        </section>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertNotIn("^tbl-a1-ss3-6", markdown)
            self.assertNotIn("^a1-ss3-6", markdown)

    def test_appendix_headings_get_semantic_section_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "appendix-heading.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Appendix Heading Sample</h1>
                      <section class="ltx_appendix" id="A1">
                        <h2 class="ltx_title ltx_title_appendix"><span class="ltx_tag ltx_tag_appendix">Appendix A </span>Prompts</h2>
                        <section class="ltx_subsection" id="A1.SS3">
                          <h3 class="ltx_title ltx_title_subsection"><span class="ltx_tag ltx_tag_subsection">A.3 </span>Cold-start Trajectory Generation Prompts</h3>
                        </section>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("## Appendix A Prompts ^sec-a", markdown)
            self.assertIn("### A.3 Cold-start Trajectory Generation Prompts ^sec-a-3", markdown)
            self.assertNotIn("^a1", markdown)
            self.assertNotIn("^a1-ss3", markdown)

    def test_unnumbered_display_equation_does_not_emit_anchor(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "unnumbered-equation.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Equation Sample</h1>
                      <section class="ltx_appendix" id="A3">
                        <h2 class="ltx_title ltx_title_appendix"><span class="ltx_tag ltx_tag_appendix">Appendix C </span>Diagnostics</h2>
                        <table class="ltx_equation" id="A3.Ex1">
                          <tr class="ltx_equation">
                            <td><math><semantics><mrow><mi>a</mi><mo>=</mo><mi>b</mi></mrow><annotation encoding="application/x-tex">a=b</annotation></semantics></math></td>
                          </tr>
                        </table>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("$$\na=b\n$$", markdown)
            self.assertNotIn("^a3-ex1", markdown)

    def test_itemize_list_preserves_bullets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "list-sample.html"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">List Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                        <div class="ltx_para">
                          <ul class="ltx_itemize">
                            <li class="ltx_item"><span class="ltx_tag ltx_tag_item">•</span><div class="ltx_para"><p class="ltx_p">First contribution.</p></div></li>
                            <li class="ltx_item"><span class="ltx_tag ltx_tag_item">•</span><div class="ltx_para"><p class="ltx_p">Second contribution.</p></div></li>
                          </ul>
                        </div>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("- First contribution.", markdown)
            self.assertIn("- Second contribution.", markdown)

    def test_figure_panel_text_blocks_are_preserved_before_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "figure-panel-text.html"
            image_path = root / "x1.png"

            html_path.write_text(
                dedent(
                    """\
                    <!DOCTYPE html>
                    <html lang="en">
                    <head><meta charset="utf-8"/></head>
                    <body>
                    <article class="ltx_document">
                      <h1 class="ltx_title ltx_title_document">Panel Text Sample</h1>
                      <section class="ltx_section" id="S1">
                        <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Intro</h2>
                        <figure id="S1.F1.1" class="ltx_figure ltx_figure_panel ltx_minipage">
                          <div class="ltx_block ltx_figure_panel ltx_minipage">
                            <p class="ltx_p ltx_align_center"><em>“<strong>Skills</strong> at training, <strong>zero</strong> at inference.”</em></p>
                            <p class="ltx_p ltx_align_right"><em>— Skill0</em></p>
                            <p class="ltx_p">Panel text before image.</p>
                          </div>
                          <img src="x1.png" alt="Refer to caption"/>
                          <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 1: </span>Comparison caption.</figcaption>
                        </figure>
                      </section>
                    </article>
                    </body>
                    </html>
                    """
                ),
                encoding="utf-8",
            )
            image_path.write_bytes(b"fake-png")

            bundle_dir = _run_local_ingest(html_path, root / "bundles", root / "work")
            markdown = (bundle_dir / "raw.md").read_text(encoding="utf-8")
            self.assertIn("“**Skills** at training, **zero** at inference.”", markdown)
            self.assertIn("— Skill0", markdown)
            self.assertIn("Panel text before image.", markdown)
            self.assertIn("![Comparison caption.](assets/images/x1.png)", markdown)

    def test_bundle_writer_copies_optional_pdf_sidecar(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "original.html"
            pdf_path = root / "original.pdf"
            output_root = root / "bundles"

            html_path.write_text("<html></html>", encoding="utf-8")
            pdf_path.write_bytes(b"%PDF-1.7 test")

            bundle_dir = create_raw_bundle(
                output_root=output_root,
                bundle_draft=BundleDraft(
                    kind="arxiv",
                    title="PDF Sidecar",
                    source_key="sidecar",
                    canonical_id="arxiv:sidecar",
                    raw_markdown="# Sample\n",
                    source_files=[
                        BundleFile(source_path=html_path, target_path=Path("source") / "original.html"),
                        BundleFile(source_path=pdf_path, target_path=Path("source") / "original.pdf"),
                    ],
                ),
            )

            self.assertTrue((bundle_dir / "source" / "original.html").exists())
            self.assertTrue((bundle_dir / "source" / "original.pdf").exists())


if __name__ == "__main__":
    unittest.main()
