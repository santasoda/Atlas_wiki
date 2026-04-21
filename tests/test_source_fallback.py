from __future__ import annotations

from textwrap import dedent
from pathlib import Path
from tempfile import TemporaryDirectory
import tarfile
import unittest

from atlas_forge.sources.arxiv import source_fallback
from atlas_forge.sources.arxiv.reference_alignment import build_reference_alignment_report, merge_alignment_into_source_catalog


class SourceFallbackTests(unittest.TestCase):
    def test_source_evidence_builds_lookup_indexes(self) -> None:
        evidence = source_fallback.SourceEvidence(
            tarball_path="",
            latex_main_file="main.tex",
            objects=[
                source_fallback.SourceObject(kind="fig", label="fig:prompt", number="12", caption="Prompt template"),
                source_fallback.SourceObject(kind="alg", label="alg:skillrl", number="1", caption="SkillRL"),
            ],
            reference_paragraphs=[],
            panel_groups=[source_fallback.SourcePanelGroup(kind="fig", child_labels=["fig:a"], child_numbers=["3"], child_captions=["A"])],
            algorithms=[
                source_fallback.SourceAlgorithm(
                    label="alg:skillrl",
                    number="1",
                    caption="SkillRL",
                    require="Req",
                    ensure="Ens",
                    steps=["step"],
                )
            ],
            figure_text_blocks=[
                source_fallback.SourceFigureTextBlock(
                    label="fig:prompt",
                    number="12",
                    title="Prompt of Skill0",
                    lines=["You are an expert agent."],
                )
            ],
            tables=[
                source_fallback.SourceTable(
                    label="tab:ablation",
                    number="2",
                    caption="Ablation",
                    html="<table></table>",
                )
            ],
        )

        self.assertEqual(evidence.caption_by_kind_number("fig", "12"), "Prompt template")
        self.assertEqual(evidence.object_number_for_label("alg:skillrl"), "1")
        self.assertEqual(evidence.algorithm_by_number("1").label, "alg:skillrl")
        self.assertEqual(evidence.table_by_number("2").label, "tab:ablation")
        self.assertEqual(evidence.figure_text_block_for(anchor="fig:prompt").number, "12")
        self.assertEqual(evidence.figure_text_block_for(number="12").label, "fig:prompt")
        self.assertEqual(len(evidence.panel_groups_for_kind("fig")), 1)
        self.assertEqual(
            [paragraph.text for paragraph in evidence.reference_paragraph_candidates({"fig:a"})],
            [],
        )

    def test_source_evidence_indexes_reference_paragraphs_by_ref(self) -> None:
        paragraph_a = source_fallback.SourceReferenceParagraph(
            text="Figure 3 and 4 summarize the same trend.",
            refs=["fig:three", "fig:four"],
        )
        paragraph_b = source_fallback.SourceReferenceParagraph(
            text="Figure 3 appears alone elsewhere.",
            refs=["fig:three"],
        )
        evidence = source_fallback.SourceEvidence(
            tarball_path="",
            latex_main_file="main.tex",
            objects=[],
            reference_paragraphs=[paragraph_a, paragraph_b],
            panel_groups=[],
        )

        candidates = evidence.reference_paragraph_candidates({"fig:three", "fig:four"})
        self.assertEqual([paragraph.text for paragraph in candidates], [paragraph_a.text, paragraph_b.text])

    def test_expand_simple_macros_handles_nested_braces(self) -> None:
        text = dedent(
            r"""
            \newcommand{\methodname}{\textsc{Skill0}}
            Title: \methodname{}
            """
        )

        expanded = source_fallback._expand_simple_macros(text)

        self.assertIn(r"\textsc{Skill0}", expanded)
        self.assertNotIn(r"\methodname", expanded)

    def test_extract_algorithm_objects_recovers_caption_from_refstepcounter_pattern(self) -> None:
        text = dedent(
            r"""
            \newcommand{\methodname}{\textsc{Skill0}}
            \refstepcounter{algorithm}
            \small
            \textbf{Algorithm \thealgorithm} \ Curriculum Learning for \methodname
            \label{algorithm}
            \begin{algorithmic}[1]
            \Require Initial policy
            \end{algorithmic}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)

        algorithms = [obj for obj in objects if obj.kind == "alg"]
        self.assertEqual(len(algorithms), 1)
        self.assertEqual(algorithms[0].label, "algorithm")
        self.assertEqual(algorithms[0].number, "1")
        self.assertIn("Curriculum Learning for Skill0", algorithms[0].caption)

    def test_extract_algorithms_supports_alg_prefixed_labels_and_require_blocks(self) -> None:
        text = dedent(
            r"""
            \begin{algorithm}[t]
            \caption{SkillRL: Recursive Skill-Augmented RL}
            \label{alg:skillrl}
            \begin{algorithmic}[1]
            \Require Base model $\pi_{\text{base}}$
            \Ensure Trained policy $\pi_{\theta^*}$
            \State Rollout trajectories
            \For{all $\tau$}
                \State Update skills
            \EndFor
            \end{algorithmic}
            \end{algorithm}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        algorithms = source_fallback._extract_algorithms(expanded, objects)

        self.assertEqual([obj.label for obj in objects if obj.kind == "alg"], ["alg:skillrl"])
        self.assertEqual(len(algorithms), 1)
        self.assertEqual(algorithms[0].label, "alg:skillrl")
        self.assertIn("Base model", algorithms[0].require)
        self.assertIn("Trained policy", algorithms[0].ensure)
        self.assertIn("for all $\\tau$ do", algorithms[0].steps[1])

    def test_extract_algorithms_supports_uppercase_algorithmic_commands(self) -> None:
        text = dedent(
            r"""
            \begin{algorithm}[t]
            \caption{SkillRL: Recursive Skill-Augmented RL}
            \label{alg:skillrl}
            \begin{algorithmic}[1]
                \REQUIRE Base model $\pi_{\text{base}}$, teacher $\mathcal{M}_T$
                \ENSURE Trained policy $\pi_{\theta^*}$
                \STATE $\mathcal{T}^+, \mathcal{T}^- \leftarrow \text{Rollout}(\pi_{\text{base}}, \mathcal{E})$
                \FORALL{$\tau^+ \in \mathcal{T}^+$}
                    \STATE $s^+ \leftarrow \mathcal{M}_T(\tau^+)$
                \ENDFOR
            \end{algorithmic}
            \end{algorithm}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        algorithms = source_fallback._extract_algorithms(expanded, objects)

        self.assertEqual(len(algorithms), 1)
        self.assertIn("Base model", algorithms[0].require)
        self.assertIn("Trained policy", algorithms[0].ensure)
        self.assertIn("for all $\\tau^+ \\in \\mathcal{T}^+$ do", algorithms[0].steps[1])

    def test_parse_algorithmic_block_stops_require_before_statex_phase_marker(self) -> None:
        block = dedent(
            r"""
            \begin{algorithmic}[1]
            \Require Executor agent $A$, frontier capacity $k$
            \Statex \phaseinitcolorInitialization
            \State $H \gets [\,]$
            \end{algorithmic}
            """
        )

        require, ensure, steps = source_fallback._parse_algorithmic_block(block)

        self.assertEqual(require, r"Executor agent $A$, frontier capacity $k$")
        self.assertEqual(ensure, "")
        self.assertIn("Initialization", steps[0])
        self.assertIn(r"$H \gets [\,]$", steps[1])

    def test_parse_algorithmic_block_treats_phase_command_as_standalone_step(self) -> None:
        block = dedent(
            r"""
            \begin{algorithmic}[1]
            \Require Executor agent $A$
            \State $s_A \gets \fn{Eval}(A, V)$
            \Comment{baseline score}
            \phase{loopcolor}{Evolution Loop}
            \For{$t = 1$ \textbf{to} $T$}
            \State step body
            \EndFor
            \end{algorithmic}
            """
        )

        require, ensure, steps = source_fallback._parse_algorithmic_block(block)

        self.assertEqual(require, r"Executor agent $A$")
        self.assertEqual(ensure, "")
        self.assertEqual(steps[0], r"$s_A \gets \text{Eval}(A, V)$ // baseline score")
        self.assertEqual(steps[1], "Evolution Loop")
        self.assertEqual(steps[2], r"for $t = 1$ **to** $T$ do")

    def test_parse_algorithmic_block_normalizes_return_and_continue_commands(self) -> None:
        block = dedent(
            r"""
            \begin{algorithmic}[1]
            \For{$t = 1$}
            \Continue
            \EndFor
            \State \Return $\arg\max_{q \in G}\; \fn{Score}(q)$
            \end{algorithmic}
            """
        )

        require, ensure, steps = source_fallback._parse_algorithmic_block(block)

        self.assertEqual(require, "")
        self.assertEqual(ensure, "")
        self.assertIn("continue", steps[1])
        self.assertIn(r"return $\arg\max_{q \in G}\; \text{Score}(q)$", steps[-1])

    def test_extract_algorithms_prefers_enclosing_algorithm_environment(self) -> None:
        text = dedent(
            r"""
            \begin{algorithm}[t]
            \caption{Algorithm A}
            \label{alg:first}
            \begin{algorithmic}[1]
            \Require First
            \State first body
            \end{algorithmic}
            \end{algorithm}

            \begin{algorithm}[t]
            \caption{Algorithm B}
            \label{alg:second}
            \begin{algorithmic}[1]
            \Require Second
            \State second body
            \end{algorithmic}
            \end{algorithm}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        algorithms = source_fallback._extract_algorithms(expanded, objects)
        by_label = {algorithm.label: algorithm for algorithm in algorithms}

        self.assertEqual(by_label["alg:first"].require, "First")
        self.assertEqual(by_label["alg:second"].require, "Second")
        self.assertIn("second body", by_label["alg:second"].steps[0])

    def test_clean_source_algorithm_text_strips_textcolor_and_textsc_macros(self) -> None:
        cleaned = source_fallback._clean_source_algorithm_text(
            r"\textcolor{blue}{$\triangleright$ Experience} \textcolor{gray}{\textit{// init}} \textsc{SkillBank}\xspace"
        )
        self.assertEqual(cleaned, "$\\triangleright$ Experience *// init* SkillBank")

    def test_clean_source_algorithm_text_preserves_literal_brace_placeholders(self) -> None:
        cleaned = source_fallback._clean_source_algorithm_text(
            r"\{skill\_context\} Your task is: \{task\_description\}."
        )
        self.assertEqual(cleaned, "{skill_context} Your task is: {task_description}.")

    def test_clean_source_algorithm_text_sanitizes_textsc_inside_math(self) -> None:
        cleaned = source_fallback._clean_source_algorithm_text(
            r"Trained policy $\pi_{\theta^*}$, evolved skill library $\textsc{SkillBank}^*$"
        )
        self.assertEqual(cleaned, r"Trained policy $\pi_{\theta^*}$, evolved skill library $\text{SkillBank}^*$")

    def test_clean_source_algorithm_text_strips_phase_color_prefixes(self) -> None:
        cleaned = source_fallback._clean_source_algorithm_text(
            r"\phaseinitcolorInitialization \phaseloopcolorEvolution \phaseevalcolorUpdate"
        )
        self.assertEqual(cleaned, "Initialization Evolution Update")

    def test_extract_figure_text_blocks_cleans_template_title_macros(self) -> None:
        text = dedent(
            r"""
            \newcommand{\methodname}{\textsc{Skill0}\xspace}
            \begin{figure}[h]
            \begin{templatebox}{Prompt of \methodname on ALFWorld}
            You are an expert agent.
            \end{templatebox}
            \caption{Prompt template used by \methodname{} for ALFWorld.}
            \label{fig:prompt_alfworld}
            \end{figure}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        blocks = source_fallback._extract_figure_text_blocks(expanded, objects)

        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].title, "Prompt of Skill0 on ALFWorld")

    def test_extract_tables_renders_tabular_as_html(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{tabular}{ll}
            \toprule
            \textbf{Type} & \textbf{Name} \\
            \midrule
            Ground truth & \texttt{speech-to-text} \\
            Prompt & \texttt{<name>} \\
            \bottomrule
            \end{tabular}
            \caption{Illustrative benchmark example.}
            \label{tab:benchmark_example}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0].label, "tab:benchmark_example")
        self.assertIn("<table>", tables[0].html)
        self.assertIn("<th><strong>Type</strong></th>", tables[0].html)
        self.assertIn("<code>speech-to-text</code>", tables[0].html)
        self.assertIn("<code>&lt;name&gt;</code>", tables[0].html)
        self.assertEqual(len(tables[0].header_rows), 1)
        self.assertEqual(len(tables[0].body_rows), 2)
        self.assertEqual([cell.html for cell in tables[0].header_rows[0].cells], ["<strong>Type</strong>", "<strong>Name</strong>"])

    def test_extract_tables_keeps_escaped_ampersands_inside_cells(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{tabular}{lccc}
            \toprule
            Method & A & B & C \\
            \midrule
            \texttt{Filter} \& \texttt{Rank} \& \texttt{Select} & 86.3 & 87.9 & 1.6 \\
            \bottomrule
            \end{tabular}
            \caption{Ablation}
            \label{tab:ablation}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 1)
        self.assertIn("<code>Filter</code> & <code>Rank</code> & <code>Select</code>", tables[0].html)

    def test_extract_tables_handles_cellcolor_and_value_macros(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{tabular}{lccc}
            \toprule
            Method & w/ $\mathcal{S}$ & w/o $\mathcal{S}$ & $\Delta$ \\
            \midrule
            \rowcolor{gray!10} \texttt{Filter} \& \texttt{Rank} \& \texttt{Select} & 86.3 & 87.9 & \posval{$\uparrow$1.6} \\
            \quad w/o \texttt{Filter} & 81.6 & 78.9 & \negval{$\downarrow$2.7} \\
            \bottomrule
            \end{tabular}
            \caption{Ablation}
            \label{tab:ablation}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 1)
        self.assertIn("<th>Method</th>", tables[0].html)
        self.assertIn("w/ $\\mathcal{S}$", tables[0].html)
        self.assertIn('<span style="color: #008000;">↑1.6</span>', tables[0].html)
        self.assertIn('<span style="color: #FF0000;">↓2.7</span>', tables[0].html)

    def test_extract_tables_handles_nested_method_macros_inside_formatting(self) -> None:
        text = dedent(
            r"""
            \newcommand{\methodname}{\textsc{Skill0}\xspace}
            \begin{table}[t]
            \begin{tabular}{lc}
            \toprule
            Method & Score \\
            \midrule
            \textbf{\methodname{}$^\star$} & 87.9 \\
            \bottomrule
            \end{tabular}
            \caption{Nested macros}
            \label{tab:nested}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 1)
        self.assertIn("<strong>Skill0$^\\star$</strong>", tables[0].html)

    def test_extract_tables_strips_inline_citation_macros_from_cells(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{tabular}{lc}
            \toprule
            Method & Score \\
            \midrule
            GPT-4o~\citep{hurst2024gpt-4o} & 48.0 \\
            \bottomrule
            \end{tabular}
            \caption{Citations}
            \label{tab:citations}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 1)
        self.assertIn("<td>GPT-4o</td>", tables[0].html)
        self.assertNotIn("citep", tables[0].html)
        self.assertEqual(tables[0].body_rows[0].cells[0].citation_keys, ["hurst2024gpt-4o"])

    def test_extract_tables_binds_each_label_to_its_nearest_tabular(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{minipage}{0.58\textwidth}
            \caption{Ablation method}
            \label{tab:ablation_method}
            \begin{tabular}{lccc}
            Method & A & B & C \\
            Foo & 1 & 2 & 3 \\
            \end{tabular}
            \end{minipage}
            \begin{minipage}{0.4\textwidth}
            \caption{Validation interval}
            \label{tab:ablation_internal}
            \begin{tabular}{lcc}
            $d$ & ALFWorld & Search-QA \\
            10 & 87.9 & 48.9 \\
            20 & 78.1 & 42.3 \\
            \end{tabular}
            \end{minipage}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 2)
        by_label = {table.label: table.html for table in tables}
        self.assertIn("Foo", by_label["tab:ablation_method"])
        self.assertNotIn("ALFWorld", by_label["tab:ablation_method"])
        self.assertIn("ALFWorld", by_label["tab:ablation_internal"])
        self.assertIn("48.9", by_label["tab:ablation_internal"])
        by_struct = {table.label: table for table in tables}
        self.assertEqual(len(by_struct["tab:ablation_method"].header_rows[0].cells), 4)
        self.assertEqual(len(by_struct["tab:ablation_internal"].header_rows[0].cells), 3)

    def test_extract_objects_pairs_multiple_captions_and_labels_within_one_env(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{minipage}{0.5\textwidth}
            \caption{Left table}
            \label{tab:left}
            \begin{tabular}{lc}
            A & 1 \\
            \end{tabular}
            \end{minipage}
            \begin{minipage}{0.5\textwidth}
            \caption{Right table}
            \label{tab:right}
            \begin{tabular}{lc}
            B & 2 \\
            \end{tabular}
            \end{minipage}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)

        labels = [obj.label for obj in objects if obj.kind == "tbl"]
        captions = [obj.caption for obj in objects if obj.kind == "tbl"]
        self.assertEqual(labels, ["tab:left", "tab:right"])
        self.assertEqual(captions, ["Left table", "Right table"])

    def test_extract_source_bibliography_entries_prefers_bibtex_fields(self) -> None:
        latex = dedent(
            r"""
            \begin{thebibliography}{9}
            \bibitem{tongyi2025}
            T. D. Team et al. (2025) Tongyi DeepResearch technical report.
            arXiv preprint arXiv:2510.24701.
            \end{thebibliography}
            """
        )
        bib = dedent(
            r"""
            @article{tongyi2025,
              title = {Tongyi DeepResearch technical report},
              author = {Team, T. D. and Li, B.},
              year = {2025},
              journal = {arXiv preprint},
              publisher = {arXiv},
              pages = {1--12},
              eprint = {2510.24701},
              archivePrefix = {arXiv},
              url = {https://arxiv.org/abs/2510.24701}
            }
            """
        )

        entries = source_fallback._extract_source_bibliography_entries(
            source_fallback._expand_simple_macros(source_fallback._strip_comments(latex)),
            {"refs.bib": bib},
        )

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.key, "tongyi2025")
        self.assertEqual(entry.title, "Tongyi DeepResearch technical report")
        self.assertEqual(entry.year, 2025)
        self.assertEqual(entry.entry_type, "article")
        self.assertIn("arXiv preprint", entry.venue)
        self.assertIn("arXiv preprint", entry.container_title)
        self.assertEqual(entry.publisher, "arXiv")
        self.assertEqual(entry.pages, "1--12")
        self.assertEqual(entry.arxiv_id, "2510.24701")
        self.assertIn("https://arxiv.org/abs/2510.24701", entry.urls)

    def test_extract_source_bibliography_entries_from_bbl_bibitems(self) -> None:
        latex = r"\begin{document}Body\end{document}"
        bbl = dedent(
            r"""
            \begin{thebibliography}{9}
            \bibitem{skillrouter2026}
            Y. Zheng et al. (2026) SkillRouter: Skill Routing for LLM Agents at Scale.
            https://arxiv.org/abs/2603.22455
            \end{thebibliography}
            """
        )

        entries = source_fallback._extract_source_bibliography_entries(latex, {"paper.bbl": bbl})

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.key, "skillrouter2026")
        self.assertEqual(entry.arxiv_id, "2603.22455")
        self.assertIn("https://arxiv.org/abs/2603.22455", entry.urls)

    def test_extract_source_bibliography_entries_extracts_github_identity(self) -> None:
        latex = dedent(
            r"""
            \begin{thebibliography}{9}
            \bibitem{skillrepo}
            Skill repo. https://github.com/openai/codex
            \end{thebibliography}
            """
        )

        entries = source_fallback._extract_source_bibliography_entries(latex, {})

        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry.github_owner, "openai")
        self.assertEqual(entry.github_repo, "codex")
        self.assertEqual(entry.canonical_url, "https://github.com/openai/codex")
        self.assertEqual(entry.target_kind, "repo")

    def test_extract_source_bibliography_entries_ignores_uncited_bibtex_entries(self) -> None:
        latex = dedent(
            r"""
            We compare against prior work~\citep{cited2026}.
            """
        )
        bib = dedent(
            r"""
            @article{cited2026,
              title = {Cited Paper},
              author = {Doe, Jane},
              year = {2026},
              url = {https://arxiv.org/abs/2601.00001}
            }

            @article{uncited2025,
              title = {Uncited Paper},
              author = {Roe, John},
              year = {2025},
              url = {https://arxiv.org/abs/2501.00001}
            }
            """
        )

        entries = source_fallback._extract_source_bibliography_entries(latex, {"refs.bib": bib})

        self.assertEqual([entry.key for entry in entries], ["cited2026"])

    def test_reference_alignment_report_prefers_source_entries_by_identity(self) -> None:
        raw_markdown = dedent(
            """\
            # Example

            ## References

            - Y. Zheng et al. (2026) SkillRouter: Skill Routing for LLM Agents at Scale. https://arxiv.org/abs/2603.22455 ^bib-bib1
            - Ref two. ^bib-bib2
            """
        )
        catalog = source_fallback.SourceReferenceCatalog(
            tarball_path="",
            latex_main_file="main.tex",
            bibliography_entries=[
                source_fallback.SourceBibliographyEntry(
                    key="skillrouter2026",
                    raw_text="SkillRouter paper 2026",
                    title="SkillRouter: Skill Routing for LLM Agents at Scale",
                    year=2026,
                    arxiv_id="2603.22455",
                )
            ],
        )

        report = build_reference_alignment_report(raw_markdown=raw_markdown, source_catalog=catalog)

        self.assertEqual(report.total_rendered_entries, 2)
        self.assertEqual(report.total_source_entries, 1)
        self.assertEqual(report.source_primary_entries, 1)
        self.assertEqual(report.fallback_rendered_entries, 1)
        self.assertEqual(report.entries[0].rendered_anchor, "bib-bib1")
        self.assertEqual(report.entries[0].source_key, "skillrouter2026")
        self.assertEqual(report.entries[0].identity_source, "source")
        self.assertEqual(report.entries[1].rendered_anchor, "bib-bib2")
        self.assertEqual(report.entries[1].identity_source, "rendered")

    def test_merge_alignment_into_source_catalog_keeps_source_and_fallback_entries(self) -> None:
        raw_markdown = dedent(
            """\
            # Example

            ## References

            - Y. Zheng et al. (2026) SkillRouter: Skill Routing for LLM Agents at Scale. https://arxiv.org/abs/2603.22455 ^bib-bib1
            - External repo. https://github.com/openai/codex ^bib-bib2
            """
        )
        catalog = source_fallback.SourceReferenceCatalog(
            tarball_path="",
            latex_main_file="main.tex",
            bibliography_entries=[
                source_fallback.SourceBibliographyEntry(
                    key="skillrouter2026",
                    raw_text="SkillRouter paper 2026",
                    title="SkillRouter: Skill Routing for LLM Agents at Scale",
                    year=2026,
                    arxiv_id="2603.22455",
                )
            ],
        )

        report = build_reference_alignment_report(raw_markdown=raw_markdown, source_catalog=catalog)
        merged = merge_alignment_into_source_catalog(source_catalog=catalog, report=report)

        self.assertEqual(merged.total_rendered_entries, 2)
        self.assertEqual(merged.source_primary_entries, 1)
        self.assertEqual(merged.fallback_rendered_entries, 1)
        by_anchor = {entry.rendered_anchor: entry for entry in merged.bibliography_entries if entry.rendered_anchor}
        self.assertEqual(by_anchor["bib-bib1"].identity_source, "source")
        self.assertEqual(by_anchor["bib-bib1"].arxiv_id, "2603.22455")
        self.assertEqual(by_anchor["bib-bib2"].identity_source, "rendered")
        self.assertEqual(by_anchor["bib-bib2"].github_owner, "openai")

    def test_extract_tables_treats_rows_before_first_midrule_as_header(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{tabular}{lccc}
            \toprule
            & \multicolumn{2}{c}{Group A} & \multicolumn{1}{c}{Group B} \\
            Method & A1 & A2 & B1 \\
            \midrule
            Foo & 1 & 2 & 3 \\
            \bottomrule
            \end{tabular}
            \caption{Two-row header}
            \label{tab:two_row}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 1)
        self.assertIn("<thead>", tables[0].html)
        self.assertIn("<th colspan=\"2\">Group A</th>", tables[0].html)
        self.assertIn("<th>Method</th><th>A1</th><th>A2</th><th>B1</th>", tables[0].html)
        self.assertIn("<tbody>", tables[0].html)
        self.assertIn("<td>Foo</td><td>1</td><td>2</td><td>3</td>", tables[0].html)

    def test_extract_tables_strips_layout_commands_and_parses_multicolumn_with_nested_format(self) -> None:
        text = dedent(
            r"""
            \begin{table}[t]
            \begin{tabular}{lcccccc}
            \toprule
            \multicolumn{7}{@{}l}{\emph{Encoder-only (no reranking)}} \\
            \addlinespace[2pt]
            Qwen3-Emb-0.6B & --- & .587 & .533 & .560 & .638 & .595 \\
            {\textnormal\rowcolor{blue!7} SR-Emb-0.6B} & SR-Rank-0.6B & \textbf{.760} & \textbf{.720} & \textbf{.740} & \textbf{.791} & .704 \\
            \bottomrule
            \end{tabular}
            \caption{Loss ablation}
            \label{tab:loss_ablation}
            \end{table}
            """
        )

        stripped = source_fallback._strip_comments(text)
        expanded = source_fallback._expand_simple_macros(stripped)
        objects = source_fallback._extract_objects(expanded)
        tables = source_fallback._extract_tables(expanded, objects)

        self.assertEqual(len(tables), 1)
        html = tables[0].html
        self.assertRegex(html, r'<t[hd] colspan="7"><em>Encoder-only \(no reranking\)</em></t[hd]>')
        self.assertIn("Qwen3-Emb-0.6B", html)
        self.assertIn("SR-Emb-0.6B", html)
        self.assertNotIn("multicolumn", html)
        self.assertNotIn("addlinespace", html)
        self.assertNotIn("textnormal", html)
        self.assertNotIn("rowcolor", html)
        self.assertGreaterEqual(len(tables[0].header_rows), 1)
        self.assertEqual(tables[0].header_rows[0].cells[0].colspan, 7)

    def test_load_primary_tex_prefers_document_entrypoint_over_macro_file(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tar_path = Path(tmpdir) / "sample.tar.gz"
            helper = Path(tmpdir) / "math_commands.tex"
            entry = Path(tmpdir) / "template.tex"
            helper.write_text(r"\newcommand{\foo}{bar}", encoding="utf-8")
            entry.write_text(
                dedent(
                    r"""
                    \documentclass{article}
                    \begin{document}
                    \input{sections/introduction}
                    \end{document}
                    """
                ),
                encoding="utf-8",
            )
            with tarfile.open(tar_path, "w:gz") as archive:
                archive.add(helper, arcname="math_commands.tex")
                archive.add(entry, arcname="template.tex")

            main_name, main_text = source_fallback._load_primary_tex(tar_path)

            self.assertEqual(main_name, "template.tex")
            self.assertIn(r"\documentclass", main_text)

    def test_load_primary_tex_inlines_input_sections(self) -> None:
        with TemporaryDirectory() as tmpdir:
            tar_path = Path(tmpdir) / "sample.tar.gz"
            entry = Path(tmpdir) / "template.tex"
            section_dir = Path(tmpdir) / "sections"
            section_dir.mkdir()
            intro = section_dir / "problem.tex"
            entry.write_text(
                dedent(
                    r"""
                    \documentclass{article}
                    \begin{document}
                    \input{sections/problem}
                    \end{document}
                    """
                ),
                encoding="utf-8",
            )
            intro.write_text(
                dedent(
                    r"""
                    \begin{table}[t]
                    \caption{Inline table}
                    \label{tab:inline}
                    \end{table}
                    """
                ),
                encoding="utf-8",
            )
            with tarfile.open(tar_path, "w:gz") as archive:
                archive.add(entry, arcname="template.tex")
                archive.add(intro, arcname="sections/problem.tex")

            main_name, main_text = source_fallback._load_primary_tex(tar_path)

            self.assertEqual(main_name, "template.tex")
            self.assertIn(r"\caption{Inline table}", main_text)
            self.assertNotIn(r"\input{sections/problem}", main_text)

    def test_find_enclosing_environment_returns_smallest_matching_block(self) -> None:
        text = dedent(
            r"""
            \begin{table}
            outer
            \begin{minipage}{0.5\textwidth}
            \caption{Inner}
            \label{tab:inner}
            \begin{tabular}{lc}
            A & B \\
            \end{tabular}
            \end{minipage}
            \end{table}
            """
        )
        idx = text.find(r"\label{tab:inner}")
        block = source_fallback._find_enclosing_environment(text, idx, ["table"])
        self.assertIsNotNone(block)
        self.assertIn(r"\begin{table}", block.body)
        self.assertIn(r"\label{tab:inner}", block.body)

    def test_find_enclosing_environment_handles_starred_env(self) -> None:
        text = dedent(
            r"""
            \begin{table*}
            \caption{Wide}
            \label{tab:wide}
            \begin{tabular}{lc}
            A & B \\
            \end{tabular}
            \end{table*}
            """
        )
        idx = text.find(r"\label{tab:wide}")
        block = source_fallback._find_enclosing_environment(text, idx, ["table"])
        self.assertIsNotNone(block)
        self.assertIn(r"\begin{table*}", block.body)

    def test_extract_source_appendix_sections_supports_section_level_cards(self) -> None:
        text = dedent(
            r"""
            \section{Additional Cases}
            \definecolor{lightgray}{RGB}{245, 245, 245}
            \begin{tcolorbox}[title=\textbf{Case 1: WebShop Footwear}]
            \textbf{Task:} I want black slip-resistant work shoes.
            \begin{tabularx}{\linewidth}{l X}
            \toprule
            \textbf{Skills} & \textbf{[foo\_002]} Verify features. \\
            \bottomrule
            \end{tabularx}
            \end{tcolorbox}
            """
        )

        stripped = source_fallback._expand_simple_macros(source_fallback._strip_comments(text))
        sections = source_fallback._extract_source_appendix_sections_from_text(stripped, {})
        by_title = {section.title: section.markdown for section in sections}

        self.assertIn("Additional Cases", by_title)
        self.assertIn("Task:", by_title["Additional Cases"])
        self.assertIn("<table>", by_title["Additional Cases"])
        self.assertNotIn("\\definecolor", by_title["Additional Cases"])

    def test_extract_source_appendix_sections_renders_mdrender_and_pyrender_includes(self) -> None:
        text = dedent(
            r"""
            \section{Agent Prompts}
            \subsection{Proposer}
            \mdrender{Proposer Agent Prompt}{appendix/prompts/proposer.md}
            \subsection{Skill-Builder}
            \pyrender{skill_builder.py}{appendix/prompts/skill_builder.py}
            """
        )
        text_map = {
            "appendix/prompts/proposer.md": "# Prompt\n\nYou are a proposer.",
            "appendix/prompts/skill_builder.py": "print('hello from builder')\n",
        }

        stripped = source_fallback._expand_simple_macros(source_fallback._strip_comments(text))
        sections = source_fallback._extract_source_appendix_sections_from_text(stripped, text_map)
        by_title = {section.title: section.markdown for section in sections}

        self.assertIn("Proposer Agent Prompt", by_title["Proposer"])
        self.assertIn("```text", by_title["Proposer"])
        self.assertIn("You are a proposer.", by_title["Proposer"])
        self.assertIn("skill_builder.py", by_title["Skill-Builder"])
        self.assertIn("```python", by_title["Skill-Builder"])
        self.assertIn("print('hello from builder')", by_title["Skill-Builder"])

    def test_extract_source_appendix_sections_supports_custom_tcolorbox_environments(self) -> None:
        text = dedent(
            r"""
            \section{Additional Cases}
            \newtcolorbox{alfcase}[2]{
                title=\textbf{#2}
            }
            \begin{alfcase}{clean-green}{Case 1: ALFWorld}
            \textbf{Task:} Clean some lettuce.
            \begin{tabularx}{\linewidth}{l X}
            \toprule
            \textbf{Step 1} & \textbf{Obs:} Fridge 1 is closed. \\
            \bottomrule
            \end{tabularx}
            \end{alfcase}
            """
        )

        stripped = source_fallback._expand_simple_macros(source_fallback._strip_comments(text))
        sections = source_fallback._extract_source_appendix_sections_from_text(stripped, {})
        by_title = {section.title: section.markdown for section in sections}

        self.assertIn("Additional Cases", by_title)
        self.assertIn("Case 1: ALFWorld", by_title["Additional Cases"])
        self.assertIn("<table>", by_title["Additional Cases"])
        self.assertNotIn("\\begin{alfcase}", by_title["Additional Cases"])
        self.assertNotIn("\\newtcolorbox", by_title["Additional Cases"])

    def test_render_source_appendix_plain_text_normalizes_simple_math_symbols(self) -> None:
        rendered = source_fallback._render_source_appendix_plain_text(
            r"[\$\checkmark$] pass, 1 $\times$ 2, A $\rightarrow$ B"
        )
        self.assertIn("✓", rendered)
        self.assertIn("×", rendered)
        self.assertIn("→", rendered)

    def test_render_source_appendix_plain_text_preserves_citation_macros_for_later_rewrite(self) -> None:
        rendered = source_fallback._render_source_appendix_plain_text(
            r"We use the default LLM-as-a-judge \cite{vu2024foundationalautoraterstaminglarge} template."
        )
        self.assertIn(r"\cite{vu2024foundationalautoraterstaminglarge}", rendered)
        self.assertIn("We use the default LLM-as-a-judge", rendered)
        self.assertIn("template.", rendered)

    def test_extract_source_appendix_sections_unwraps_table_wrappers(self) -> None:
        text = dedent(
            r"""
            \subsection{Agent Execution Prompts}
            \begin{table}[H]
            \caption{Prompt A.1}
            \label{tab:prompt_a1}
            \begin{tabularx}{\textwidth}{|X|}
            \hline
            \textbf{Prompt A.1: ALFWorld Agent Execution with Skills} \\ \hline
            \textbf{System Prompt:} \\
            You are an expert agent. \\ \hline
            \end{tabularx}
            \end{table}
            """
        )

        stripped = source_fallback._expand_simple_macros(source_fallback._strip_comments(text))
        sections = source_fallback._extract_source_appendix_sections_from_text(stripped, {})
        by_title = {section.title: section.markdown for section in sections}

        self.assertIn("Agent Execution Prompts", by_title)
        self.assertIn("Table: Prompt A.1", by_title["Agent Execution Prompts"])
        self.assertIn("<table>", by_title["Agent Execution Prompts"])
        self.assertNotIn(r"\begin{table}", by_title["Agent Execution Prompts"])


if __name__ == "__main__":
    unittest.main()
