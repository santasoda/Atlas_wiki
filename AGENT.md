# Atlas Forge Agent Guide

## Goal

这个仓库现在只做一件事：

- 获取官方 `arXiv HTML`
- 转成高保真 `raw.md`
- 发布到 Obsidian 作为 Atlas 的 raw source

主线不再包含 PDF 解析、MinerU、多后端合并或公式 donor 逻辑。旧实现全部下沉到：

- `.cache/paperreader/legacy_pdf/`

## Canonical Workflow

推荐入口：

```bash
.venv/bin/python -m atlas_forge ingest 1810.04805 --config atlas_forge.local.yaml
```

也支持：

```bash
.venv/bin/python -m atlas_forge ingest https://arxiv.org/abs/1810.04805 --config atlas_forge.local.yaml
.venv/bin/python -m atlas_forge ingest /path/to/original.html --config atlas_forge.local.yaml
```

默认成功产物位于：

- `data/bundles/<bundle>/`

其中：

- `raw.md`
  - Obsidian 主阅读文件，也是模型默认读取入口
- `assets/`
  - `raw.md` 依赖的本地图片资源
- `source/original.html`
  - 不可变 source truth
- `source/original.pdf`
  - 对 arXiv 抓取输入额外保留的 sidecar 原件，不参与主解析链
- `source/fetch.json`
  - 仅存 fetch-layer 返回值，不内嵌 renderer/source-fallback 诊断
- `source/.atlas_forge/object-needs.json`
  - renderer/source-fallback 的对象恢复需求摘要
- `source/.atlas_forge/source-evidence.json`
  - source fallback 的完整结构证据；不要在 `fetch.json` 里重复内嵌
- `manifest.json`
  - 最小 bundle 元信息

如果启用了 Obsidian publish，本地 bundle 会被转换成最小 published raw 视图再写入：

- `<vault>/<raw_root>/<bundle-name>/`

## Current Code Layout

### Main packages

- `atlas_forge/sources/arxiv/fetch.py`
  - 处理 arXiv id / arXiv URL / 本地 HTML 输入
- `atlas_forge/sources/arxiv/parse.py`
  - CLI 参数定义
- `atlas_forge/sources/arxiv/draft.py`
  - 将 arXiv fetch 结果整理成 source-owned `BundleDraft`
- `atlas_forge/sources/arxiv/object_needs.py`
  - 统一分析 HTML 中哪些对象需要 source-backed recovery
- `atlas_forge/sources/arxiv/ingest.py`
  - arXiv ingest orchestration
- `atlas_forge/sources/arxiv/render/`
  - 官方 arXiv HTML 到 `raw.md` 的渲染子包
  - `__init__.py`
    - 公开渲染入口
  - `document.py`
    - 文档级 traversal 与标题/摘要装配
  - `blocks.py`
    - block dispatch 与 section/figure/table/bibliography 渲染
  - `inline.py`
    - inline/listing/footnote 渲染
  - `math.py`
    - math TeX 提取与 equation 规范化
  - `links.py`
    - 锚点与链接规范化
  - `common.py`
    - 渲染共享清理与文本辅助函数
- `atlas_forge/sources/arxiv/assets.py`
  - 图片资源本地化
- `atlas_forge/sources/arxiv/source_fallback.py`
  - source tarball 侧的对象提取
  - 当前负责 algorithm / template-like figure text / source table 提取

- `atlas_forge/bundle/layout.py`
  - bundle 命名与 slug 规则
- `atlas_forge/bundle/draft.py`
  - source 与 bundle 之间的薄中间对象
- `atlas_forge/bundle/write.py`
  - 仅根据 `BundleDraft` 写出 `raw.md / assets / source / manifest.json`

- `atlas_forge/runtime/config.py`
  - 最小配置模型
- `atlas_forge/runtime/paths.py`
  - `atlas_forge.yaml` 读取与路径解析
- `atlas_forge/runtime/cleanup.py`
  - job 清理

- `atlas_forge/publish/obsidian.py`
  - 发布 bundle 到 Obsidian vault
- `atlas_forge/cli.py`
  - 薄入口，只负责分发到 arXiv ingest

### Keep Thin

以下文件不应该重新长成“大一统脚本”：

- `atlas_forge/cli.py`
- `atlas_forge/sources/arxiv/ingest.py`

复杂逻辑应继续下沉到更小的模块。

## Fidelity Rules

保真优先级高于“纯 Markdown 洁癖”。

当前规则：

- 表格保留在 `raw.md` 内联，不拆侧文件
- 外链保留为裸 URL，不包 `[]()`
- 仅为有明确导航价值的结构保留可跳转锚点：章节、图、表、公式、算法、参考文献、脚注
- 不要把普通段落或 DOM 级碎片锚点大量写进 `raw.md`
- 内部引用优先保持为标准 Markdown 链接，避免把 Obsidian 专有语法大量暴露给模型
- 复杂表格允许保留受控 HTML
- 复杂样式只保留有语义价值的部分
- 任何不确定的结构，优先保留而不是压扁

对象级 truth source 规则：

- 正文段落、章节、普通行内内容：`HTML-first`
- algorithm：`source-first`
- 含有大量正文内容的 template / foreignObject figure：`source-first`
- pseudo-table 或 HTML 明显失真的 table：`source-first`
- 原生复杂 HTML 结果表：当前仍以 `HTML-first` 为主，除非 HTML 结构明显坏掉
- panel 子图/子表引用：当 source 参与时，默认走 `source graph or no rewrite`，不要继续用弱猜测改写

不要把这条策略误读成“全部 HTML-first”或“全部 source-first”。当前主线是按对象类型分档，而不是单一后端统一。

不要为了“更干净”牺牲引用关系或表格信息。

## Configuration

配置文件：

- `atlas_forge.yaml`
  - 仓库提交的可移植 baseline
- `atlas_forge.local.yaml`
  - 本地未跟踪配置；跨机器续开发时通过 `--config atlas_forge.local.yaml` 使用

当前主线只关心这些字段：

```yaml
paths:
  bundle_root: data/bundles
  work_root: data/work
obsidian:
  enabled: false
  vault_root: ""
  raw_root: Atlas/raw/papers
```

不要重新引入旧 PDF 管线相关配置。

跨机器续开发的唯一配置合同是：

- 机器相关路径不要写回提交态 `atlas_forge.yaml`
- 机器相关值写到未跟踪的 `atlas_forge.local.yaml`
- 运行时使用 `--config atlas_forge.local.yaml`

像 `--obsidian-root` 这样的路径型 flag 仍可用于临时调试，但不属于长期 continuity contract。

本地 arXiv bundle 当前还会额外写：

- `source/.atlas_forge/source-references.json`

这是 Phase B 引用对齐的 source-primary 输入，不要把它再塞回 `fetch.json`。

发布到 Obsidian 时，当前允许保留的唯一 machine sidecar 是：

- `.atlas_forge/source-references.json`

对于没有 arXiv HTML 页的论文，published raw 还会额外保留：

- `<short_slug>--<version_id>.pdf`

此外，vault 根目录当前还会维护 corpus-level machine indexes：

- `Atlas/raw/.atlas_forge/raw-index.json`
- `Atlas/raw/.atlas_forge/relation-index.json`

## Validation

改完代码后，优先跑：

```bash
.venv/bin/python -m unittest discover -s tests -v
```

如果只改 HTML 转换行为，至少跑：

```bash
.venv/bin/python -m unittest tests.test_arxiv_html_fidelity -v
```

如果改了 ingest / 配置 / 发布逻辑，至少跑：

```bash
.venv/bin/python -m unittest tests.test_html_ingest tests.test_package_layout -v
```

如果改动影响最终输出，还应重生成样本：

- 如果你在本地维护了额外的 fidelity 样本或外部样本重生成脚本，请用你自己的本地工作流刷新它们。
- 不要把外部样本脚本路径或机器专属实验目录写回提交态文档。

## Documentation Sync Rule

只要修改影响以下任一项，就必须同步更新文档：

- CLI 入口
- 目录结构
- 配置字段
- 输出契约
- 验证方式

最少要求：

- 改入口或结构：更新 `AGENT.md`
- 改样本实验约束：更新 `experiments/arxiv_html_fidelity/README.md`
- 改运行方式：更新 `README.md`

不要只追加新说明；必须同时删掉过时描述。
