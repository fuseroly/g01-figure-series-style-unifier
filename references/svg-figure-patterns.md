# SVG 图稿：布局格式、常见版式与保留规则

## 1. 脚本依赖的 SVG 约定

- 对象用 `<g data-object="<type>" data-node="1">` 包裹，一个组 = 一个被描绘的对象；校验器与 `write_result.py` 据此计数（`data-legend="1"` 的图例图标不计）。
- 文字必须是真正的 `<text>`/`<tspan>`，不用轮廓化路径，保证可编辑。
- 根元素保留 `width/height/viewBox`，并带 `data-style-name`、`data-style-version`。
- 素材只能内联（SVG）或以 data URI 嵌入（PNG/JPG），不允许 `http://`、`file://` 或相对路径外链。
- 对象类型名用英文小写（`cell`、`nanoparticle`、`petri_dish`）；中文名会经 `common.canon_object()` 归一化（细胞→cell，蛋白/酶/抗体→protein，纳米颗粒→nanoparticle …）。

## 2. layout.json（compose_svg.py 的输入）

```json
{
  "canvas": {"width": 800, "height": 400, "background": "#FFFFFF"},
  "title": {"text": "Treatment", "x": 400, "y": 48, "align": "middle"},
  "subtitle": {"text": "optional", "x": 400, "y": 72},
  "elements": [
    {"type": "panel", "id": "p1", "x": 60, "y": 100, "width": 300, "height": 260, "role": "primary", "label": "Stage 1", "label_pos": "top-left", "dash": false},
    {"type": "icon", "id": "e1", "object": "protein", "x": 200, "y": 180, "size": 110, "label": "Protein A", "label_pos": "bottom", "sublabel": "50 nM"},
    {"type": "text", "role": "label", "x": 400, "y": 380, "text": "48 h", "align": "middle", "weight": "bold", "color": "muted", "max_width": 180},
    {"type": "arrow", "from_id": "e1", "to_id": "e2", "label": "transfection", "kind": "straight", "dash": false, "color": "outline"},
    {"type": "arrow", "from": [100, 300], "to": [260, 300]},
    {"type": "line", "from": [60, 90], "to": [740, 90], "dash": true},
    {"type": "legend", "x": 640, "y": 120, "columns": 1, "items": [{"object": "cell", "label": "Cell"}, {"swatch": "primary", "label": "Group A"}]}
  ]
}
```

| 字段 | 说明 |
|---|---|
| `canvas` | 画布像素尺寸；**宽高比必须与被替换图一致**（横/竖方向不变） |
| `icon` | 一个对象。`x,y` 为中心，`size` 为边长；`label_pos` ∈ bottom/top/left/right/none |
| `text` | `role` ∈ title/label/caption/unit 决定字号；`align` ∈ start/middle/end；`color` 为调色板角色名或 hex |
| `arrow`/`line` | 端点可用坐标 `[x,y]` 或元素 id（`from_id`/`to_id`），用 id 时自动从对象外框边缘出发/到达；`kind` ∈ straight/elbow |
| `panel` | 分组框，`role` 决定边框与标签颜色 |
| `legend` | 图例：对象图标或色块 + 标签 |

绘制顺序：panel → icon → 连接线 → 文字/图例，保证标签在最上层。文字默认带背景色描边光晕（`paint-order="stroke"`），避免压在线条上不可读。

## 3. 替换或新增图稿时的保留规则

1. 读原 SVG 的 `viewBox`（或案例给的尺寸），新画布沿用同一宽高比；横版流程图不要改成竖版。
2. 有原图时先用 `inspect_case.py --svg-to-layout 原图.svg --layout-out 草稿.json` 导出布局草稿：画布尺寸、每个对象组（按 `data-object`、`<title>/<desc>` 或 id 识别）的中心与大小、紧邻其下的标签、独立文字、带箭头的连线都会被保留；文字位置不含 transform，需对照案例微调。
3. 对象清单以案例 `objects` 为准：数量、类型、标签逐一对应，每个对象一个 `icon` 元素。案例未提及的对象不加。
4. 原图标题与所有标签照抄（包括单位、n 值、处理条件），不翻译、不改写。
5. 箭头方向、分组框、图例与原图一致；只有案例明确要求改动时才改。
6. 旧图只有位图时，用它判断版式与对象数量，再按本文件合成 SVG；在 result.json 的 notes 写明"依据位图重建"。

## 4. 常见版式

- **横向流程**（canvas ≥ 1.4:1）：标题居中；对象在 y = 高度 0.45 处等距排布，间距 ≥ 1.6×图标尺寸；箭头 `from_id/to_id` 串联；标签在图标下方；处理条件写在箭头上方。
- **纵向流程**（canvas ≤ 0.75:1）：对象在 x = 宽度 0.5 处纵向排布；标签放在右侧（`label_pos: right`）。
- **分组面板**：`panel` 先画，对象放在面板内；面板标签 `top-left`；同一面板内对象同色系（`object_types` 决定）。
- **对照/图例**：右侧或底部放 `legend`，图例项数等于系列中出现的对象类型数。

## 5. 旧图换肤（restyle_svg.py）要点

- 只改表现属性：`fill/stroke/stop-color/color`、`font-family/font-size/font-weight`、`stroke-width`，以及内联 `style` 与 `<style>` 块。
- `--swap-icons` 仅替换在 assets_map 中登记过素材的对象组；图标放进原组包围盒（按 circle/rect/path 坐标估算，支持 translate/scale/rotate/matrix 变换链），位置与数量不变。
- `<image>` 元素若能识别为某对象（`data-object` 或文件名含对象名）且登记了 PNG 素材，则替换 href 为登记素材。
- 不改 `viewBox/width/height`，不改文字，不增删元素（图标替换是一组换一组）。

## 6. PNG 预览

`render_png.py` 依次尝试 cairosvg → resvg → resvg_py → svglib → Inkscape → Edge/Chrome 无头截图 → ImageMagick，所有外部进程不使用管道输出，适配受限沙箱。全部失败时返回 1 并列出尝试过的后端：这是运行环境限制，应如实记录（status 保持 partial 或在 notes 说明），不要伪造 PNG 文件。

## 7. 常见错误

| 现象 | 原因 | 处理 |
|---|---|---|
| 校验"colours outside the palette" | 绕过脚本手改了 SVG，或该色是语义色 | 用脚本重做；语义色加入 `preserve_colors` |
| 校验"fonts outside the series stack" | 图中残留旧字体，常来自 `<style>` 块 | 用 `restyle_svg.py` 重新处理 |
| 校验"text lost" | 重画了本应只换肤的图 | 改用 restyle 路径 |
| 校验"object counts changed" | 图标元素多了/少了 | 对照案例 `objects` 修 layout |
| 校验"external hrefs" | `<image href="...png">` 指向文件 | 用 `compose_svg.py`/`restyle_svg.py` 重新嵌入 |
| 图标线宽过粗 | 手工内联图标未补偿缩放 | 通过 `icon_svg_group`（compose/restyle 自动调用） |
