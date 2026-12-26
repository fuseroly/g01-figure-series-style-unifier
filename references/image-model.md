# 生图模型：发现、调用与一致性控制

生图模型只用于**生成对象图标素材**（一种对象一张，登记进 assets_map 后在所有图稿中复用），不用于生成整张图稿——整图必须是由 layout 合成、文字可编辑、对象可计数的 SVG。

## 1. 发现运行时如何提供生图能力（按顺序）

1. `environment/resources.yaml`（通常在 `/app/environment/` 或任务根目录）：找 `image`、`image_generation`、`text_to_image`、`tools`、`models` 条目，记下模型名、端点或命令。
2. `/input/task.md` 中"工具 / 可用模型 / 生图"小节。
3. 当前 Agent 自身的工具列表：若 Harness 直接提供图像生成工具（函数调用），优先用它，不要绕到 shell。
4. 环境变量名（只看名字，不打印值）：`IMAGE_API_BASE`、`IMAGE_API_KEY`、`IMAGE_MODEL`（OpenAI 兼容接口），或 `IMAGE_CLI`（命令行工具模板）。
5. 本机 CLI：`which bohr`（`bohr --help` 中可能有图像/多模态命令）、`python3 -c "import openai"`。

把发现结果对照 `image_gen.py` 支持的两种后端；若运行时是第三种形式，用一次请求写一个 ≤ 30 行的适配脚本放在 `/app/work`，不要花多次请求反复试错。

## 2. 调用

```bash
# OpenAI 兼容：设置 IMAGE_API_BASE/IMAGE_API_KEY/IMAGE_MODEL 后
python3 "$SKILL/scripts/image_gen.py" --object cell --out /app/work/assets/cell.png \
    --prompt "single mammalian cell, round with visible nucleus, teal outline" --style style.json --map assets_map.json --seed 7
# 命令行工具：IMAGE_CLI='imgen --prompt-file {prompt_file} --out {out} --size {size}'
```

脚本行为：提示词 = 对象描述 + `style.icon_style.style_prompt_suffix`（整个系列共用同一后缀）→ 请求方图 → 后处理（近白/透明背景裁边、补成正方形、缩放到 `icon_style.size`）→ 计算 sha256 → 写入 `assets_map.json`：`{"asset": "assets/cell.png", "source": "generated", "prompt": "…", "seed": 7, "sha256": "…"}`。密钥只从环境变量读取，不会打印或落盘。

## 3. 一致性控制

| 手段 | 做法 |
|---|---|
| 同一风格描述 | 所有提示词共用 `style_prompt_suffix`（扁平矢量、统一线宽、限定配色、纯白背景、无文字、无阴影） |
| 固定种子 | 同一系列用同一 `--seed`，减少风格漂移 |
| 同一尺寸与背景 | 请求 1024×1024，后处理统一到 512×512 透明 PNG |
| 配色约束 | 提示词中写明对象颜色（与 `object_types` 一致），或在 SVG 中以 `color` 角色统一着色 |
| 一次生成、全程复用 | 每种对象只生成一次；`assets_map.json` 已有条目时不再生成 |

## 4. 预算与回退

- 每次生图 = 1 次模型请求 + 10–60 秒；对象类型超过 12 种时，只为案例点名的关键对象生图，其余用内置图标（`assets/icons/*.svg`，25 种）。
- `image_gen.py` 返回 3 表示没有可用后端：直接使用内置图标，并在 `assets_map.json` 中标 `source: "builtin"`，在 result.json 的 notes 说明。
- 生成结果与对象不符（如把"细胞"画成细菌）时，最多重试 1 次并修改描述；仍不符则改用内置图标，不要把错误素材登记为确认素材。

## 5. 登记与复用

`assets_map.json` 是"素材对应关系"的交付物，新增图稿时只需读取它：同一对象类型自动取同一素材，`restyle_svg.py --swap-icons` 与 `compose_svg.py` 都按它解析。变更素材时更新条目并重新生成所有受影响图稿，保证系列一致。
