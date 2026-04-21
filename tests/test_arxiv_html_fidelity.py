from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest

from atlas_forge.sources.arxiv import convert_arxiv_html_to_raw_markdown, write_raw_markdown_from_arxiv_html


SAMPLES_ROOT = Path(__file__).resolve().parents[1] / "experiments" / "arxiv_html_fidelity" / "samples"


def _read_sample_html(arxiv_id: str) -> str:
    if not SAMPLES_ROOT.exists():
        raise unittest.SkipTest("arXiv HTML fidelity samples are not present in experiments/arxiv_html_fidelity/samples")
    return (SAMPLES_ROOT / arxiv_id / "source" / "original.html").read_text(encoding="utf-8")


@unittest.skipUnless(SAMPLES_ROOT.exists(), "arXiv HTML fidelity samples are not present in experiments/arxiv_html_fidelity/samples")
class ArxivHtmlFidelityTests(unittest.TestCase):
    def test_conversion_keeps_title_abstract_and_references_without_page_chrome(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2602.08234"))

        self.assertIn("# SkillRL: Evolving Agents via Recursive Skill-Augmented Reinforcement Learning", markdown)
        self.assertIn("## Abstract", markdown)
        self.assertIn("## References", markdown)
        self.assertNotIn("Back to Abstract", markdown)
        self.assertNotIn("Why HTML?", markdown)

    def test_conversion_recovers_display_equation_tex(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2604.02268"))

        self.assertIn("$$\nh_{t}=\\{o_{1},o_{2},\\ldots,o_{t}\\}\n\\tag{1}\n$$", markdown)
        self.assertNotIn("Equation (1).", markdown)

    def test_conversion_preserves_true_html_tables_with_caption(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2602.08234"))

        self.assertIn("Table 1:", markdown)
        self.assertIn("<table", markdown)
        self.assertIn("Performance on ALFWorld and WebShop.", markdown)
        self.assertIn("rowspan=\"2\"", markdown)
        self.assertIn("colspan=\"7\"", markdown)

    def test_conversion_retains_inline_footnotes_as_markdown_footnotes(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2603.22455"))

        self.assertIn("SkillRouter[^1]", markdown)
        self.assertIn("[^1]:", markdown)
        self.assertIn("https://github.com/zhengyanzhao1997/SkillRouter", markdown)

    def test_conversion_renders_algorithm_blocks_as_live_listings(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2604.02268"))

        self.assertNotIn("```text", markdown)
        self.assertIn("**Algorithm 1.** Curriculum Learning for Skill0 ^alg-1", markdown)
        self.assertIn("`1:` Initial policy $\\pi_{\\theta}$; reference model $\\pi_{\\text{ref}}$;", markdown)
        self.assertIn("`6:` **for** stage $s=1,\\ldots,N_{S}$ **do**", markdown)

    def test_writer_exports_sample_html_to_raw_markdown_file(self) -> None:
        html_path = SAMPLES_ROOT / "2602.08234" / "source" / "original.html"

        with TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "raw.md"

            written_path = write_raw_markdown_from_arxiv_html(html_path, output_path)

            self.assertEqual(written_path, output_path)
            self.assertTrue(output_path.exists())

            markdown = output_path.read_text(encoding="utf-8")
            self.assertIn("# SkillRL: Evolving Agents via Recursive Skill-Augmented Reinforcement Learning", markdown)
            self.assertIn("## References", markdown)

    def test_conversion_preserves_spacing_across_inline_fragments(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2602.08234"))

        self.assertIn("## 1 Introduction", markdown)
        self.assertIn("Figure 1: (a) Overview of the SkillRL pipeline.", markdown)
        self.assertIn("Yao et al., [2022b](#^bib-1)", markdown)
        self.assertIn("Shinn et al., [2023](#^bib-64)", markdown)
        self.assertIn("Figure [1](#^fig-1)(a)", markdown)
        self.assertNotIn("[[#^S1-F1-7-2|Figure 1]]", markdown)
        self.assertNotIn("[[#^S4-T1-2-1|Table 1]]", markdown)

    def test_conversion_normalizes_math_and_equation_groups_for_obsidian(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2602.08234"))

        self.assertIn("\\tag{1}", markdown)
        self.assertIn("\\tag{2}", markdown)
        self.assertNotIn("Equation (2).", markdown)
        self.assertNotIn("\\footnotesize", markdown)
        self.assertNotIn("\\textsc{SkillBank}{}", markdown)
        self.assertIn("\\text{SkillBank}", markdown)

    def test_conversion_renders_algorithm_caption_without_code_fence(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2602.08234"))

        self.assertIn("**Algorithm 1.** SkillRL: Recursive Skill-Augmented RL", markdown)
        self.assertNotIn("```text", markdown)
        self.assertIn("`0:` Base model $\\pi_{\\text{base}}$", markdown)
        self.assertIn("`20:` **for** epoch $=1$ to $N$ **do**", markdown)

    def test_conversion_cleans_reference_links_preserves_semantic_caption_colors_and_extracts_appendix(self) -> None:
        markdown = convert_arxiv_html_to_raw_markdown(_read_sample_html("2602.08234"))
        markdown_with_varied_links = convert_arxiv_html_to_raw_markdown(_read_sample_html("2604.02268"))

        self.assertNotIn("External Links:", markdown)
        self.assertNotIn("External Links:", markdown_with_varied_links)
        self.assertIn("https://www.anthropic.com/news/claude-3-family", markdown)
        self.assertNotIn("<https://www.anthropic.com/news/claude-3-family>", markdown)
        self.assertIn("https://arxiv.org/abs/2509.25123", markdown_with_varied_links)
        self.assertNotIn("[Link](https://arxiv.org/abs/2509.25123)", markdown_with_varied_links)
        self.assertNotIn("Cited by:", markdown)
        self.assertIn('<span style="color: #FF8000;">General Skills</span>', markdown)
        self.assertIn('<span style="color: #0080FF;">Task-Specific Skills</span>', markdown)
        self.assertIn("Case 3: ALFWorld Examine Task", markdown)
        self.assertIn("Result: SUCCESS (Optimal 3 Steps)", markdown)

    def test_writer_localizes_relative_assets_and_keeps_tables_inline(self) -> None:
        html = dedent(
            """\
            <!DOCTYPE html>
            <html lang="en">
            <head>
            <meta charset="utf-8"/>
            <base href="https://arxiv.org/html/9999.00001v1/"/>
            </head>
            <body>
            <article class="ltx_document">
              <h1 class="ltx_title ltx_title_document">Synthetic Sample</h1>
              <section class="ltx_section" id="S1">
                <h2 class="ltx_title ltx_title_section"><span class="ltx_tag ltx_tag_section">1 </span>Section</h2>
                <figure class="ltx_figure" id="S1.F1">
                  <img alt="Synthetic figure" src="x1.png"/>
                  <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_figure">Figure 1: </span>Example figure.</figcaption>
                </figure>
                <figure class="ltx_table" id="S1.T1">
                  <figcaption class="ltx_caption"><span class="ltx_tag ltx_tag_table">Table 1: </span>Long synthetic table.</figcaption>
                  <table>
                    <tbody>
                      <tr><th>Col A</th><th>Col B</th></tr>
                      <tr><td>1</td><td>row 1</td></tr>
                      <tr><td>2</td><td>row 2</td></tr>
                      <tr><td>3</td><td>row 3</td></tr>
                      <tr><td>4</td><td>row 4</td></tr>
                      <tr><td>5</td><td>row 5</td></tr>
                      <tr><td>6</td><td>row 6</td></tr>
                      <tr><td>7</td><td>row 7</td></tr>
                      <tr><td>8</td><td>row 8</td></tr>
                      <tr><td>9</td><td>row 9</td></tr>
                      <tr><td>10</td><td>row 10</td></tr>
                      <tr><td>11</td><td>row 11</td></tr>
                      <tr><td>12</td><td>row 12</td></tr>
                      <tr><td>13</td><td>row 13</td></tr>
                    </tbody>
                  </table>
                </figure>
              </section>
            </article>
            </body>
            </html>
            """
        )

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            html_path = root / "original.html"
            image_path = root / "x1.png"
            output_path = root / "raw.md"

            html_path.write_text(html, encoding="utf-8")
            image_path.write_bytes(b"not-a-real-png")

            write_raw_markdown_from_arxiv_html(html_path, output_path)

            markdown = output_path.read_text(encoding="utf-8")
            self.assertIn("![Synthetic figure](assets/images/x1.png)", markdown)
            self.assertIn("Table 1: Long synthetic table.", markdown)
            self.assertIn("<table>", markdown)
            self.assertIn("<tr><td>13</td><td>row 13</td></tr>", markdown)
            self.assertTrue((root / "assets" / "images" / "x1.png").exists())
            self.assertFalse((root / "assets" / "tables").exists())
