# 变更记录

格式：`版本 · 日期 · 内容`。规则集改动单独标注，因为改规则会影响已发布结论的可比性。

## v0.3.0 · 2026-12-21 · 结果分段契约与 case 级示意 SVG

- `candidates[]` 固化透传 `segments`（铜段分段 `{label,mm,vias}`）与 `bridges`（器件桥接 `{label,mm}`），顶层补 `blocked_bodies`；公开 CLI 可复现分段数字
- 回路平衡恒等自检：`loop_path_mm = copper_mm + Σ bridges.mm + via_vdrop_mm`，分段漏算即报错
- SVG 改为一 case 一图（case=板/回路类型/主电容），图内标注板名、回路类型、位号容值、回路长/面积/过孔；跨板对照只走数字表，图不承担并排比较
- 标签布局修复：宽度回视防越界、比例尺留标签余量、标签矩形轻量碰撞避让、`$` 开头自动网名不外露；含绕本体短标靠右保底
- CLI `svg` 新增 `case` 模式（默认）：每条结果落一个 `<id>_<kind>_<cap>.svg` 到目录；保留 `vertical/horizontal` 多板并排兼容
- 新增 `tests/unit/test_cli.py` 与分段平衡、网名抑制、标签边界单测

## v0.2.0 · 2026-12-20 · G1 输入/输出热回路度量

- 落地 G1 度量底座：锚点解析 → 铜域可见性测地线最短路 → 回路长度 / 围合面积 / 过孔数 / 候选回路
- 输入、输出回路复用同一度量底座：输入段 `vin/gnd/ic桥/cap桥`，输出段 `vout/gnd/ind桥/cap桥`
- 铜段按多边形域内可见性最短路求解，支持铺铜孔洞；过孔跨层铜域建模
- 板厚参数化：过孔垂直段按 板厚 × 孔数计入回路总长，缺省板厚 0（只算平面投影）
- 端点口径取焊盘朝向回路侧的边沿交点；桥接按两焊盘相对侧边沿间距
- 新增 `geom/`（几何基元 + 可见性测地线）、`report/`（示意 SVG）模块与对应单测
- CLI：`run` 跑度量、`svg` 出示意图；输入为归一化 mm 板模型 JSON
- 规则集 G1 描述同步为输入/输出回路；G2–G8 仍待实现

## v0.1.0 · 2026-12-18 · 骨架

- 建立仓库结构：`src/dcdc_phys_check/{cli,model,adapter,engine,metrics,report}`、`tests/{unit,fixtures,e2e}`、`examples/`、`docs/`
- 定稿规则集 `rules/checks.yaml`：G1–G8 共八项，判据分 structural / numeric 两类
- 数值判据阈值暂全部未标定，verdict 输出 `INFO`（原则：未标定项不得伪装成 PASS）
- 许可定为 Apache-2.0
