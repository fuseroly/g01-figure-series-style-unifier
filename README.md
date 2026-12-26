# figure-series-style-unifier

一个可复用的 Skill：指导 AI 在**不改变科学内容**的前提下，统一一组科研插图（示意图、流程图、方法图）的素材与视觉风格，并让新增或替换的图稿继续沿用已确认的素材映射与样式规则。

## 适用场景

- 一篇论文或一套汇报里有多张同类图稿，对象画法、配色、字体不一致，需要统一。
- 需要新增或替换其中一张图，并保持与系列一致。
- 案例给出了对象清单、可用素材、参考图或样式规则，要求交付实际图稿、可复用的素材映射与样式配置、`result.json`。

不适用：从零创造科学内容、照片级修图、应由 matplotlib/Origin 重新绘制的统计数据图。

## 安装位置

整个目录即 Skill 包，入口为 `SKILL.md`。Harbor 约定挂载到 `/skills/weekly-skill`；其他环境放在 Agent 的技能目录即可。脚本从自身所在目录解析 `assets/`，不依赖当前工作目录。

## 调用方式

```bash
SKILL=/skills/weekly-skill
cd /app/work
python3 "$SKILL/scripts/inspect_case.py" /input/case.json --task-md /input/task.md --save case_summary.json
python3 "$SKILL/scripts/build_style.py" --out style.json --base /input/inputs/series/style.json          # case-given style (any schema); or --from-series / --rules / --reference-image
python3 "$SKILL/scripts/restyle_svg.py" /input/inputs/series/series_a.svg /app/output/figures/series_a.svg --style style.json --map /input/inputs/series/assets_map.json --map-out assets_map.json --swap-icons --extract-assets assets
python3 "$SKILL/scripts/restyle_svg.py" /input/inputs/series/series_b.svg /app/output/figures/series_b.svg --style style.json --map assets_map.json --swap-icons
python3 "$SKILL/scripts/inspect_case.py" --svg-to-layout /input/inputs/series/series_c.svg --layout-out fig3.layout.json   # draft, then edit to the case
python3 "$SKILL/scripts/compose_svg.py" fig3.layout.json /app/output/figures/fig3.svg --style style.json --map assets_map.json
python3 "$SKILL/scripts/render_png.py" /app/output/figures/fig3.svg /app/output/figures/fig3.png
python3 "$SKILL/scripts/validate_outputs.py" --case /input/case.json --output /app/output --style style.json --map assets_map.json --originals /input --report validation.json
python3 "$SKILL/scripts/write_result.py" --case /input/case.json --output /app/output --style style.json --map assets_map.json --validation validation.json
```

每个脚本都支持 `-h`。`SKILL.md` 给出完整流程、决策规则与预算分配；`references/` 给出案例与契约、样式系统、布局格式、生图模型的细节。

## 输入与输出

输入：案例 JSON（图稿、对象规格、素材、样式要求、`output_contract`）、题面、原始图稿与素材。
输出：统一风格后的 SVG 图稿（按要求附 PNG 预览）、`style.json`、`assets_map.json`、`result.json`（含 `case_id` 与契约字段，`status` 为 `complete` 或 `partial`）。

## 运行要求

- Python 3.8+，标准库即可运行全部脚本。
- 可选：Pillow（文字测量、PNG 裁边、参考图取色）；任一 SVG 光栅化后端（cairosvg、resvg、svglib、Inkscape、Edge/Chrome、ImageMagick）用于 PNG 预览。
- 可选：生图模型（OpenAI 兼容接口或命令行工具），缺失时自动使用内置 SVG 图标。

## 目录

```
SKILL.md                      入口：流程、决策规则、预算
README.md                     本文件
references/                   案例与契约、样式系统、SVG 布局与图稿模式、生图模型
scripts/                      inspect_case / build_style / restyle_svg / compose_svg / render_png / validate_outputs / write_result / image_gen / common
assets/style.default.json     默认样式令牌
assets/icons/*.svg            29 种常见对象的内置图标（统一 24 网格、1.5 线宽；含试管、培养箱、酶标仪）
examples/                     合成示例：输入 case、合成图、style.json
```

## 已知限制

- `restyle_svg.py` 依赖对象组带 `data-object` 或可识别的 id/class；无标记的旧图只能统一颜色与字体，不能替换对象图标。
- 对象包围盒由坐标数值估算，忽略 path 的曲线控制点以外的变换，极端嵌套变换下图标位置可能有偏差（会以 warning 报告）。
- 字体统一依赖字体栈；运行时缺少字体时由渲染器回退，脚本会提示在 notes 中说明。
- PNG 预览取决于运行时是否有光栅化后端；缺失时脚本如实失败，不生成伪造文件。
