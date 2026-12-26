# 案例输入与交付契约

## 1. 输入的位置

| 位置（Harbor 约定） | 内容 |
|---|---|
| `/input/case.json` | 案例全部结构化信息：图稿、对象、素材、样式、交付契约 |
| `/input/task.md` | 题面；可能补充工具、命名、禁用项 |
| `/input/...` | 原始图稿（SVG/PNG）、素材（SVG/PNG）、参考图、案例给定的样式与素材表、术语表 |
| `/app/work` | 工作目录：style.json、assets_map.json、layout、报告、生成的图标 |
| `/app/output` | 交付目录：契约要求的每个路径 + result.json |

本题公开的输入清单（四个测试案例，均为单轮）给出了实际形态：文件放在 `inputs/series/` 下，`series_a.svg` 与 `series_b.svg`（其中一个案例另有 `series_c.svg`）是待统一的图稿，**每个案例都附带 `style.json`**；一个案例附带 `assets_map.json` 与三个器材素材 SVG（`sample_tube.svg`、`incubator.svg`、`plate_reader.svg`），另一个附带 `terms.csv` 术语表。案例文件本体不公开，它们的 JSON 结构要到运行时用 `inspect_case.py` 读取，不要按这里的描述去猜字段名。

### 案例给定文件的用法

- `style.json`：用 `build_style.py --base <文件>` 导入。脚本识别 `colors`/`palette`、`font`/`fontFamily`、`fontSizes`、`strokeWidths`、`"primary": "#hex"`、`*_color` 等常见写法；其余键在 note 中逐条列出，由你翻译成 `--set` 覆盖（例如 `"rules": "细线"` → `--set strokes.outline=1.0`）。导入后仍以案例给定的值优先，不要再用默认值覆盖。
- `assets_map.json`：用 `restyle_svg.py --map <文件> --map-out assets_map.json` 读取并归一化为工作副本；`{"sample_tube": "sample_tube.svg"}`、列表形式和本 Skill 的原生形式都能识别，相对路径按该文件所在目录解析。不要修改 `/input` 下的文件。
- `terms.csv`：用 `inspect_case.py --terms` 打印。每个术语是对应对象或步骤在全部图稿中的唯一标签写法；合成新图时逐字使用，换肤时不改动原文。
- 器材素材 SVG：直接作为该对象类型的素材（`--swap-icons`）；若某对象类型没有素材，内置图标库里有试管、培养箱、酶标仪等 29 种，仍缺时用参考图稿的画法（`--extract-assets`）。

`inspect_case.py` 按同义词递归查找，不要求固定结构。它识别的键（大小写、`-`/`_` 不敏感）：

| 语义 | 常见键名 |
|---|---|
| case_id | `case_id`, `caseId`, `id`, `case` |
| 交付契约 | `output_contract`, `contract`, `outputs`, `deliverables`, `required_outputs`, `expected_outputs`, `expected_artifacts`, `result_schema` |
| 图稿 | `figures`, `series`, `existing_figures`, `panels`, `figure_list`, `图稿` |
| 素材 | `assets`, `materials`, `asset_library`, `available_assets`, `resources`, `素材` |
| 样式 | `style`, `style_reference`, `style_rules`, `visual_style`, `style_guide`, `design_tokens`, `样式` |
| 对象规格 | `objects`, `object_types`, `entities`, `nodes`, `object_specs`, `对象` |
| 参考图 | `reference_images`, `reference_image`, `style_reference_image`, `references`, `参考图` |
| 任务文本 | `task`, `instruction`, `description`, `requirements`, `要求` |

输出里带 `at=` 的路径说明该值在哪里被找到（例如 `figures[0].objects` 表示计数是逐图的）。标记 `UNRESOLVED` 的语义和 `unresolved top-level keys` 里的键，必须到原始 JSON 中读取；不要用常见结构去猜。

## 2. 图稿条目可能携带的信息

- `file`/`path`：源文件。SVG 可直接换肤；PNG/JPG 只能作为版式与内容的参照，需要重新合成 SVG。
- `action`/`role`/`operation`：`restyle|keep|unify|preserve`（只换表现层）、`replace|substitute`（同位置换新图）、`new|add|create`（新增）。没有该字段时看题面。
- `objects`/`nodes`：`[{type, count, label?}]`，规定该图中每个对象类型的数量与标签。这是校验器核对数量的依据，也是写 layout.json 的依据。
- `labels`/`texts`/`description`：必须原样保留或出现的文字。

## 3. output_contract 的读法

契约项通常是对象列表，也可能是字符串列表或 name→spec 的映射：

```json
[
  {"name": "fig1", "path": "figures/fig1.svg", "type": "svg", "required": true},
  {"name": "fig1_png", "path": "figures/fig1.png", "type": "png", "required": false},
  {"name": "style_config", "path": "style.json", "type": "json", "required": true},
  {"name": "asset_mapping", "path": "assets_map.json", "type": "json", "required": true},
  {"name": "status", "type": "string", "enum": ["complete", "partial"], "required": true},
  {"name": "figure_list", "fields": ["figures", "node_counts"]}
]
```

- 有 `path` 的项：文件必须**恰好**出现在该路径（相对 `/app/output`；写成 `/app/output/...` 或 `outputs/...` 前缀时按同一位置处理）。
- 没有 `path`、只有 `name` 的项：是 `result.json` 的字段。
- `type` 决定校验方式：svg 解析、png 魔数、json 解析；`required=false` 的缺失只是 WARN。
- `enum`/`allowed_values`：取值只能从中选，`status` 只用 `complete`/`partial`。
- 契约完全没有时：交付 `figures/*.svg`（+要求的 PNG）、`style.json`、`assets_map.json`、`result.json`，并在 notes 说明契约缺失。

## 4. result.json 的约定

`write_result.py` 生成的内容：

```json
{
  "case_id": "sample-01",
  "status": "complete",
  "generated_at": "2026-12-26T10:30:32+00:00",
  "figures": [{"path": "figures/fig1.svg", "nodes": {"cell": 2}, "node_total": 2, "text_elements": 4,
               "style": "default-scientific-series", "png_preview": "figures/fig1.png", "sha256": "…"}],
  "outputs": [{"path": "figures/fig1.svg", "bytes": 9413, "sha256": "…"}],
  "style_config": "style.json",
  "asset_mapping": "assets_map.json",
  "validation": {"PASS": 24, "WARN": 0, "FAIL": 0},
  "notes": "what was restyled / composed, limitations",
  "fig1": "figures/fig1.svg"
}
```

- `status`：校验无 FAIL 且契约齐全 → `complete`；否则 `partial`，并在 `unresolved` 列出缺项。
- 契约有 `name` 的路径项，会把 `name: path` 也写入顶层，方便按字段名读取。
- 所有数值（数量、哈希、字节数）来自实际文件，不可手填。

## 5. 禁止事项

- 改动原始图稿的文字内容、对象数量、画布方向与宽高比。
- 用占位文字、示例数据或"TODO"填充；引用外部 URL 或本机路径的素材（必须内嵌为 data URI 或内联 SVG）。
- 在任何文件中写入令牌、密钥、账号。
- 把未经 `validate_outputs.py` 检查的结果标记为 `complete`。
