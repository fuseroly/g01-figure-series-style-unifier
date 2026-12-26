# 样式系统（style.json）

一份 `style.json` 描述整个系列的视觉规则；每张图稿只通过它取值，因此"统一"由构造保证，而不是靠逐图比对。

## 1. 令牌

```json
{
  "version": "1.0", "name": "default-scientific-series",
  "palette": {
    "background": "#FFFFFF", "text": "#1F2937", "muted": "#6B7280", "outline": "#374151",
    "primary": "#2563EB", "secondary": "#0EA5E9", "accent": "#F59E0B", "highlight": "#EF4444",
    "success": "#10B981", "purple": "#7C3AED", "pink": "#EC4899", "teal": "#14B8A6",
    "indigo": "#6366F1", "brown": "#92400E", "gray": "#9CA3AF",
    "object_types": {"cell": "#0EA5E9", "protein": "#10B981"}
  },
  "typography": {
    "family": ["Noto Sans SC", "Source Han Sans SC", "Microsoft YaHei", "PingFang SC", "Helvetica Neue", "Arial", "sans-serif"],
    "mono_family": ["JetBrains Mono", "Consolas", "Menlo", "monospace"],
    "title_size": 18, "label_size": 12, "caption_size": 10, "unit_size": 9,
    "weight_regular": 400, "weight_bold": 700, "fill": "#1F2937"
  },
  "strokes": {"outline": 1.5, "arrow": 1.5, "frame": 1.0, "divider": 0.75, "emphasis": 2.5},
  "shapes": {"corner_radius": 6, "icon_padding": 0.08, "arrowhead": "triangle", "arrowhead_size": 8, "dash_pattern": "6 4", "icon_frame": "none"},
  "layout": {"canvas": {"width": 1200, "height": 800}, "margin": 40, "grid": 8, "label_gap": 8},
  "icon_style": {"size": 512, "background": "transparent", "line_weight": 1.5, "rendering": "flat-outline",
                 "style_prompt_suffix": "flat vector icon, uniform thin outline, limited palette, plain white background, centered, no text, no shadow, no gradient"},
  "preserve_colors": ["#B91C1C"],
  "source": {"kind": "series|rules|reference_image|default", "reference": ["orig/fig1.svg", "orig/fig2.svg"], "notes": "…"}
}
```

| 令牌 | 作用 | 使用方 |
|---|---|---|
| `palette.<role>` | 语义角色色。`object_types` 把对象类型固定到某一角色色或自定义色，使同一对象跨图同色 | restyle 的颜色映射、compose 的图标着色、validate 的允许色集合 |
| `typography.family` | 字体栈；第一个在运行时可用的字体生效，其余为回退 | 所有 `<text>` 的 `font-family` |
| `title/label/caption/unit_size` | 四档字号。旧图的任意字号按"≥0.85×档位"就近吸附 | restyle、compose |
| `strokes.*` | 线宽档：分隔线、边框、轮廓/箭头、强调 | restyle 吸附、compose 箭头与边框、图标内线宽 |
| `shapes.*` | 圆角、图标内边距、箭头形状与虚线 | compose、restyle 的图标替换 |
| `icon_style.*` | 生成图标的尺寸、背景、提示词后缀 | image_gen、compose |
| `preserve_colors` | 永不重映射的颜色（热图、警示色、品牌色） | restyle、validate |

## 2. 从案例要求得到令牌

1. **案例给了样式配置**（`style`、`design_tokens`、`style.json`）→ 以它为 `--base`，只补缺失的键，不改已有值。
2. **题面是规则文本**：
   - 颜色词或 hex → `--set palette.primary=#…`（主色）、`secondary`（辅色）、`accent`（强调色）。"蓝绿配色" → primary 蓝、secondary 青。
   - "细线 / 简洁" → `strokes.outline=1.0`、`arrow=1.0`；"粗线 / 强调" → 1.8–2.0。
   - "无衬线" 用默认栈；"衬线 / Times" → `--set 'typography.family=["Noto Serif SC","Source Han Serif SC","Georgia","serif"]'`。
   - 对象专色 → `--object-color cell=#0EA5E9`，一种对象一条。
3. **参考图** → `--reference-image`：取面积最大的浅色为背景、最深色为文字色、饱和色按面积依次填 primary/secondary/accent…。字体无法从图片提取，保持默认并在 `source.notes` 写明。
4. **已有多张 SVG** → `--from-series`：出现最多的字体作为首选；所有颜色聚类后按"保留区别"的原则映射到角色色，并输出 `color_map.json` 供每张图共用（见第 3 节）。
5. **什么都没有** → 默认令牌。

无论来源如何，`build_style.py` 的 `source` 字段记录推导依据；一旦写出，整个案例不再修改，新增图稿只读取。

## 3. 颜色映射规则

`restyle_svg.py` 对图中每个颜色按以下顺序处理：

1. 在 `preserve_colors` 中 → 原样保留。
2. 在 `--color-map`（系列级映射）中 → 使用映射值。
3. 否则按亮度/饱和度分类：近白 → `background`；深灰 → `text`；中灰 → `muted`/`outline`；饱和色 → 按色相优先、ΔE 其次选择角色色，且**两个明显不同的颜色不映射到同一角色**（已被占用且色差大时改选次近角色；无空闲角色则保留原色并给出 warning）。

这样做的目的：统一配色的同时不抹掉原图用颜色表达的类别区别。需要固定某对象颜色时，用 `object_types`，映射会优先命中。

## 4. 字体

- 字体栈兼顾中英文；中文优先 Noto Sans CJK / 思源黑体 / 微软雅黑 / 苹方，英文回退 Helvetica/Arial。
- 运行时用 `fc-list : family | sort -u` 查看可用字体；若栈中无一可用，保留栈（渲染器回退），并在 result.json 的 notes 中说明，不要把字体名改成不存在的字体。
- 旧图所有 `font-family` 被替换为同一栈；`font-size` 吸附到四档；`font-weight` 吸附到 400/700；`<style>` 块与内联 `style=""` 同样处理。

## 5. 图标处理

- 同一对象类型 → 同一素材（`assets_map.json`），同一颜色（`object_types`，未指定时按类型顺序分配角色色并保持稳定）。
- 内置图标在 24 网格上以 1.5 线宽绘制；`compose_svg.py`/`restyle_svg.py` 内嵌时自动补偿缩放，使渲染线宽恒等于 `strokes.outline`。
- 替换旧图中的对象时，图标放入原对象组的包围盒并留 `icon_padding` 的边距，位置与大小不变。
