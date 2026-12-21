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
- **不读器件手册**：不解析参数表、不建器件模型、不算热耗散。DCDC 段只靠网络命名约定与拓扑连通性识别。
- **不重做 DRC**：线宽线距的规则检查归 EDA 自己的 DRC。G5 只回答"实际几何与载流所需能力的差距"。
- **不做场求解**：EMI 频谱、S 参数、IR-Drop 不在范围内。

---

## 三、怎么跑

```bash
pip install -e .

# 跑 G1 热回路度量：输入归一化板模型 JSON，输出结果 JSON
dcdc-check run --in cases.json --out results.json

# 复现仓库自带两块真实板案例（参考板 / 优化版，各含输入 + 输出回路）
dcdc-check run --in examples/ref_board.json --out results_ref.json
dcdc-check run --in examples/opt_board.json --out results_opt.json

# 一 case 一图：每条结果落一个 SVG 到目录（case = 板 / 回路类型 / 主电容），默认模式
dcdc-check svg --in results_ref.json --out cases/

# 兼容：多板并排/堆叠到单个 SVG（horizontal 横向并排，vertical 纵向堆叠）
dcdc-check svg --in results_opt.json --out loop.svg --layout vertical
```

退出码：全部条目成功 0；含 error 条目 1。stdout 只输出 JSON（svg 命令除外）。

### 输入契约

`cases[]` 每条：

| 字段 | 说明 |
| --- | --- |
| `id` | 案例标识 |
| `board` | 归一化板模型：`components / pads / lines / vias / pours`，坐标 mm |
| `roles` | 角色清单，按字段自动探测回路类型 |

`examples/` 下的单板文件是另一种结构：一份 `board` 配 `roles: {input, output}` 两套角色，`run` 命令会按回路展开成两条结果（`id` 追加 `-input` / `-output`）。

输入规格：`ic / input_caps / sw_net / vin_net / gnd_net`；输出规格：`ic / inductor / out_caps / sw_net / vout_net / gnd_net`。`expect` 字段在入口剥离，不参与计算。

### 输出契约

每条含 `ok`、`error` 与回路度量字段：`loop_path_mm`（含板厚垂直段）、`copper_mm`、`loop_area_mm2`、`loop_via_count`、`via_vdrop_mm`、`cap / cap_value`、`loop_anchors`、`loop_area_polygon`、`blocked_bodies`、`candidates[]`。分段铜距与器件桥接按回路类型给扁平字段：输入 `vin_mm / gnd_mm / ic_bridge_mm / cap_bridge_mm`；输出 `vout_mm / gnd_mm / ind_bridge_mm / cap_bridge_mm`。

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
| 优化版 | 输入 | C1 10uF | 7.115706 | 5.952386 | 4.408640 | 0 |
| 优化版 | 输出 | C6 22uF | 12.018268 | 9.930388 | 13.338867 | 0 |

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
