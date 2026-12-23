# DCDC 布局体检器 · dcdc-phys-check

对 DCDC 电源段做一次**可量化的布局核查**，输出带数值、失效机理和依据的体检结果。

不用大模型，不做生成。它只做一件事：**把"这块板子画得对不对"从口头争论变成可以核对的数字。**

> 当前版本：G1 功率回路（输入 / 输出 hot loop）度量已落地；G2–G8 规则待实现。阈值未标定，结论只出 `INFO`，不出 PASS / FAIL。

> 参赛话题：#嘉立创EDA AI生态热身赛（嘉立创 EDA「AI 驱动硬件开发工具生态热身赛」· 工具生态赛道）

---

## 一、它查什么

八项检查，每一行对应一个真实会烧板或虚焊的失效模式。

| 编号 | 检查项 | 判据类型 | 对应失效 |
| --- | --- | --- | --- |
| G1 | 功率回路（输入 / 输出 hot loop）路径长度、围合面积与过孔数 | 数值 | 寄生电感抬高峰值电压，MOS 过冲、EMI 超标 |
| G2 | SW 节点铜皮面积、周长、与地平面投影重叠 | 数值 | dv/dt 点面积过大，辐射与容性耦合增强 |
| G3 | 地平面连续性（连通域数、跨分割走线数） | 结构 | 回流绕行形成大环路，共模辐射与地弹 |
| G4 | 功率地回路实际路径与绕行比 | 结构 + 数值 | 源极电位被抬高，等效削弱驱动 |
| G5 | 功率路径最小宽度与孤立窄颈 | 结构 + 数值 | 局部收窄成热点，大电流下温升失控 |
| G6 | 反馈采样点是否在输出电容下游、与 SW 的平行距离 | 结构 + 数值 | 稳态误差与开关抖动 |
| G7 | 电感投影区内铺铜与开槽情况 | 结构 | 涡流与额外损耗，辐射加剧 |
| G8 | 开尔文采样是否成对、是否共段 | 结构 | 铜阻引入误差，小阻值检流偏差数十个百分点 |

**判据分两类，这点很重要：**

- **结构判据**只判"有/无、连/断、共/不共"——比如地平面被切成几块、采样线是否共段。二值结论，不需要任何阈值，结论不可辩。
- **数值判据**输出数值，需要阈值才能判 PASS/FAIL。

**阈值未标定的项只输出数值、判 `INFO`，不判 PASS/FAIL。** 未标定项不得伪装成通过——这是本项目的一条硬规矩。宁可少给结论，不给假结论。

---

## 二、它不查什么

明确划界，避免被当成它做不到的事来评价：

- **不做瞬态计算**：开关损耗、纹波、环路相位裕度、负载阶跃 Droop、容差分析，一概不做。
- **不读器件手册**：不解析参数表、不建器件模型、不算热耗散。器件关系由人按位号声明，网络在板模型上反查，不做角色自动识别。
- **不重做 DRC**：线宽线距的规则检查归 EDA 自己的 DRC。G5 只回答"实际几何与载流所需能力的差距"。
- **不做场求解**：EMI 频谱、S 参数、IR-Drop 不在范围内。

---

## 三、怎么跑

```bash
pip install -e .

# 主形态：工程入口，落标准化出口目录（metrics.json/csv/manifest + 主回路 SVG）
# <工程> 认 工程名 / uuid / 本地 dump 路径；工程名由已注册后端枚举解析
# 不给 --roles 时从板模型自动推断 IC / 电感 / 输入输出电容位号；给 --roles 则手工位号覆盖
dcdc-check export --project <工程名 | 工程 uuid | dump JSON 路径> [--roles roles.json] --out out/

# 底层兼容：case 文件（板模型内嵌或引用板模型文件），CI / 离线复现 / 第三方集成
dcdc-check export --in cases.json --out out/

# 只出结果 JSON（stdout 同时打印一份）
dcdc-check run --in cases.json --out results_ref.json

# 从已有结果补图：一 case 一图（case = 板 / 回路类型 / 主电容），默认模式
dcdc-check svg --in results_ref.json --out cases/

# 兼容：多板并排 / 堆叠到单个 SVG（horizontal 横向并排，vertical 纵向堆叠）
dcdc-check svg --in results_ref.json --out loop.svg --layout vertical
```

`run` 与 `export` 的分工：`run` 只吐结果 JSON；`export` 额外按工程落 `metrics.json`（逐量数值）、`metrics.csv`（行表，含候选行）、`manifest.json`（行 ↔ 图关联 + 口径版本）与主回路 SVG（候选不出图）。`export` 重跑同一目录时，上一套产物归档到 `<YYYYMMDDHHMMSS>/` 子目录，不覆盖丢失。

### 两个入口（`--in` 与 `--project` 互斥）

| 入口 | 什么时候用 | 传什么 |
| --- | --- | --- |
| `--in cases.json` | 底层兼容入口：直接给板模型 / case 文件，供 CI、离线复现、第三方集成 | 一份 case JSON：内嵌归一化板模型，或引用板模型文件（结构见下节） |
| `--project <工程> [--roles roles.json]` | 工程入口主形态：缺省从板模型自动推断位号；给 `--roles` 则手工位号覆盖（调试回归口），网络名不用填 | `<工程>` 认**工程名**（由已注册后端枚举解析，同名多命中命令行选序号）、**工程 uuid**（后端在客户端打开工程再 dump）、**dump JSON 路径**（离线 / 复现）；`roles.json` 可选，只填位号 |

**`--project` 传什么、不传什么（容易踩的点）：**

- 支持：工程名（由已注册后端枚举解析，同名多命中命令行列候选选序号）；工程 uuid（后端在已登录客户端打开工程、全量只读 dump）；dump JSON 文件路径（探针导出的转储，离线可跑）。
- 不支持：直接传 `.eprj3` 工程文件。工程包解析属适配侧后端，公开仓不内置；误传工程文件会按 JSON 解析失败退出。
- 公开仓默认**未注册任何 EDA 后端**。此时给 `--project` 报「未安装 EDA 适配后端」，退出码 2，不抛栈；具体后端在适配侧注册后接入。
- `project` 字段决定 `export` 的输出目录名；不给时回退路径 stem → uuid 前 8 位 → case id。完整路径 / uuid 仍留在行表 `project` 字段供追溯。

`--roles` 为可选覆盖口：不给时由推断层从板模型自动选出 IC / 电感 / 输入输出电容；给了 `roles.json` 则以手工位号为准（调试回归对照用）。`roles.json` 顶层填工程名，input/output 只填位号；板厚由后端从板叠层（stackup）换算带出，roles 不填；网络名一个都不用填（由位号在板模型上反查；反查不唯一时才在 roles 里显式覆盖 `*_net`）：

```json
{
  "project": "OPT-BOARD",
  "input":  {"ic": "U1", "inductor": "L1", "caps": ["C1", "C2"]},
  "output": {"ic": "U1", "inductor": "L1", "caps": ["C6", "C7"]}
}
```

退出码：全部条目成功 0；含 error 条目 1；未注册后端 / 参数互斥等入口错误 2。stdout 只输出 JSON（svg 命令除外）。

### `--in` 指向什么（底层兼容入口）

`--in` 是一个 case JSON 文件，文件结构有两种：

| 文件结构 | 顶层 | 说明 |
| --- | --- | --- |
| 单板文件 | `id` + `board` + `roles` | `roles` 是 `{input: {...}, output: {...}}` 时按回路展开成两条，`id` 追加 `-input` / `-output`；`roles` 直接写扁平角色字段时原样一条 |
| 多 case 文件 | `cases: [{id, board, roles}, ...]` | 逐条展开，单条同样支持 `input` / `output` 双子字典 |

`case.board` 本身有三种取值：

| 取法 | 写法 |
| --- | --- |
| 内嵌板模型 | 直接写归一化 board dict（`examples/` 就是这种） |
| 板模型文件路径 | 写路径字符串，相对路径以 `--in` 文件的**所在目录**为基准 |
| 文件引用对象 | `{"file": "...", "source": "board"}`，同一路径在一次运行内只加载一次 |

文件里若带 EDA dump 包装（顶层有 `value` 字段，或 `source` 写 `dump`），会直接报错——公开仓不含平台适配层，dump 得先经私有适配器转成归一化 board。

**想让一块板落成一个目录，在 case 里给 `project` 字段。** 不给时 `project` 回退为 `id`，单板文件那种展开就会裂成两个工程目录：

```bash
# 不带 project → 两个工程目录，各一套产物
dcdc-check export --in examples/ref_board.json --out out/
#   out/REF-BOARD-input/    metrics.json  metrics.csv  manifest.json  U1_input_C1.svg
#   out/REF-BOARD-output/   metrics.json  metrics.csv  manifest.json  U1_output_C7.svg

# 带 project: "REF-BOARD" → 一个工程目录，输入输出两张图同处
dcdc-check export --in ref_with_project.json --out out/
#   out/REF-BOARD/          metrics.json  metrics.csv  manifest.json
#                           U1_input_C1.svg  U1_output_C7.svg
```

### 输入契约

`cases[]` 每条：

| 字段 | 说明 |
| --- | --- |
| `id` | 案例标识 |
| `project` | 工程名，决定 `export` 的输出目录；缺省回退为 `id` |
| `board` | 归一化板模型：`components / pads / lines / vias / pours`，坐标 mm（工具从工程导出的中间态，见下节） |
| `roles` | 位号级角色清单；回路类型靠显式 `kind` 或旧键（`input_caps` / `out_caps` / `*_net`）判定，位号级的 `caps` 两侧同名、不带方向，平铺 case 必须给 `kind` |

`examples/` 下的单板文件是另一种结构：一份 `board` 配 `roles: {input, output}` 两套角色，`run` / `export` 都按回路展开成两条结果（`id` 追加 `-input` / `-output`；`project` 缺省时目录名随之分裂，见上节）。

**roles 只填位号，不填网络名。** 芯片、电容、电感按位号给出，网络由位号在板模型上反查：

| 回路 | 必填位号 | 可选覆盖 |
| --- | --- | --- |
| 输入 | `ic`、`caps`（输入电容位号列表）、`inductor`（SW 反查的关系法参照，与 `sw_net` 二选一） | `vin_net` / `gnd_net` / `sw_net`，反查不唯一时才显式指定 |
| 输出 | `ic`、`inductor`、`caps`（输出电容位号列表） | `vout_net` / `gnd_net` / `sw_net`，反查不唯一时才显式指定 |

输入侧 `inductor` 仅作 SW 网络反查的参照，不进入输入回路的段/桥接计算；与显式 `sw_net` 二选一，二者都不给时按 `invalid_input` 报错。位号级写法样板见 `examples/roles_opt_board.json`（只含位号，不含板厚与网络名；该文件是格式样板，公开仓无 EDA 后端时不能直接 `--in` 跑）。

**平铺 case 写位号级，`kind` 必填。** `caps` 在输入和输出两侧同名，本身不携带方向，工具没法从位号反推这条 case 属于哪一侧。两种写法二选一：

- 单条平铺 case：显式给 `"kind": "input"` 或 `"kind": "output"`
- 一份板配两套角色：`roles: {input: {...}, output: {...}}`（`examples/` 的写法，展开时自动带上类型）

两条都不给、又没有旧键或网络名作线索时，这条 case 只能按输入处理；写成输出回路会收到一句指向 `vin_net` 的报错，别被它带偏去查 VIN。

`board_thickness_mm`（板厚 mm）由后端从板叠层（stackup）换算带出，roles 不填；取值链为显式参数 → `board.board_thickness_mm` → 缺省 0.0。过孔数 > 0 而板厚缺失（≤0）时，结果置 `thickness_missing=True` 交上游标记，不静默按 0 板厚计算垂直段。旧键 `input_caps` / `out_caps` 继续直接可读；网络名反查为零或多个候选无法唯一确定时，按 `invalid_input` 报错并点名缺什么；位号在板模型中找不到按 `missing_anchor` 报错。`expect` 字段在入口剥离，不参与计算。

### 板模型从哪来

`board`（`components / pads / lines / vias / pours`）是工具从 EDA 工程导出的**归一化中间态**，不需要人手造：一块板的铺铜轮廓就有上百个点。本仓只消费这份中间态；工程到板模型的读取适配层属于平台耦合部分，不在本仓（见文末注脚）。

- 主入口是 `--project <工程>` 工程入口：缺省自动推断位号，`--roles` 可选作手工覆盖；`--in` case 文件保留为底层兼容入口（供 CI / 离线复现 / 第三方集成）。
- 工程入口已可用：`<工程>` 认工程名（后端枚举解析，同名多命中命令行列候选、选序号）、工程 uuid、dump JSON 路径。本仓默认不内置 EDA 后端，需在适配侧注册后接入，未注册时给出可读报错。

### 输出契约

每条含 `ok`、`error` 与回路度量字段：`loop_path_mm`（含板厚垂直段）、`copper_mm`、`loop_area_mm2`、`loop_via_count`、`via_vdrop_mm`、`cap / cap_value`、`loop_anchors`、`loop_area_polygon`、`blocked_bodies`、`candidates[]`。分段铜距与器件桥接按回路类型给扁平字段：输入 `vin_mm / gnd_mm / cap_bridge_mm`；输出 `sw_mm / vout_mm / gnd_mm / ind_bridge_mm / cap_bridge_mm`。IC 两脚（VIN↔GND、SW↔GND）之间只作包络闭合边，芯片内部路径由封装确定性决定，不度量桥长。

`candidates[]` 每条固化透传 `segments:[{label,mm,vias}]`（铜段分段距离）与 `bridges:[{label,mm}]`（器件桥接段），与顶层扁平字段一一对应；`blocked_bodies` 记录包络穿越的器件本体禁区（`{edge, blocker}`），面积字段在其存在时为"含绕本体"口径，不可脱离该字段单独引用。回路平衡恒等式：`loop_path_mm = copper_mm + Σ bridges.mm + via_vdrop_mm`。

> `.eprj3` 工程到归一化板模型的读取适配层属于平台耦合部分，不在本仓。

---

## 四、规则与依据

全部规则集中在 [`rules/checks.yaml`](rules/checks.yaml)，不散落在代码里。每条规则写清：判据类型、输出字段、失效机理、阈值来源。

阈值来源按优先级取用，且必须可回查：器件厂商 layout guide（记页码）→ IPC 或公开行业值（记条款）→ 案例分布标定。

---

## 五、可复现

- `tests/unit/` 一条规则一套用例，含边界与错误分支（退化几何、自交多边形、未知算子必须报错，不许静默返回 0）。
- `tests/fixtures/` 只放脱敏后的几何与网络 JSON，**不含任何厂商手册或第三方工程原件**。
- `examples/` 放两块真实板的脱敏归一化模型与期望输出，端到端复现；`tests/e2e/` 逐条比对 `examples/expected/`。

### 复现案例

```bash
pip install -e .

# 跑两块板的输入 / 输出回路
dcdc-check run --in examples/ref_board.json --out results_ref.json
dcdc-check run --in examples/opt_board.json --out results_opt.json

# 端到端比对期望结果（容差 1e-6）
python -m unittest discover -s tests/e2e -t .
```

`examples/expected/` 由当前 HEAD 代码实跑生成，不手改数字；度量口径变更后重跑覆盖：

```bash
python tools/gen_expected.py
```

四块案例的期望结果（HEAD 实跑值，单位 mm / mm²）：

| 案例 | 回路 | 主电容 | 回路长 | 铜距 | 围合面积 | 过孔 |
| --- | --- | --- | --- | --- | --- | --- |
| 参考板 | 输入 | C1 10uF | 8.625213 | 7.459353 | 4.836248 | 0 |
| 参考板 | 输出 | C7 22uF | 18.924581 | 13.634161 | 15.327753 | 2 |
| 优化版 | 输入 | C1 10uF | 7.030249 | 5.864389 | 4.003992 | 0 |
| 优化版 | 输出 | C6 22uF | 5.377903 | 3.284943 | 13.045180 | 0 |

口径备注：

- 围合面积是锚点包络面积，含电感本体禁区绕行；候选 `blocked_bodies` 非空时为"含绕本体"口径，不可脱离该字段单独引用。
- 上述数值基于当前铜域可见性测地线口径，未与真实回流中心线对照；阈值未标定，结论只出 `INFO`。
- 案例几何的来源与许可见 [`examples/NOTICE.md`](examples/NOTICE.md)。

---

## 六、许可

Apache-2.0。允许商用与二次开发，附专利授权条款。

---

维护方：深圳市微唐工业技术有限公司（Shenzhen Weitang Industrial Technology Co., Ltd.）
问题与建议：请提 Issue。
