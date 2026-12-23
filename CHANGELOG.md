# 变更记录

格式：`版本 · 日期 · 内容`。规则集改动单独标注，因为改规则会影响已发布结论的可比性。

## v0.5.0 · 2026-12-22 · 输入形态收敛位号级 + 工程入口骨架

- `roles` 收敛位号级：`ic` / `caps` / `inductor` 按位号声明，网络由位号在板模型上反查；`vin_net` / `gnd_net` / `sw_net` / `vout_net` 降为反查不唯一时的可选覆盖；旧键 `input_caps` / `out_caps` 继续透传可读
- 反查失败分类：位号在板模型中找不到按 `missing_anchor`，反查为零或多个候选无法唯一确定按 `invalid_input`，报错点名缺什么；无交集电容候选级跳过并留 note，不拖垮其余
- CLI 预留 `--project` / `--roles` 工程入口骨架，与 `--in` 互斥；新增可插拔工程加载协议 `adapters`（注册点 + `load(project) -> board`），公开仓注册表默认为空、无后端给可读报错，EDA 后端隔离在适配侧注册
- 板厚取值链补 `None` 兜底；度量口径与数值一行不动，`examples/expected` 不重算
- README 输入口径同步：板模型标注为工具从工程导出的中间态、不需手写；`--in` 定位为底层兼容入口
- `sw_net` 反查改关系法优先（`ic ∩ inductor`），输入回路可带 `inductor` 作同一参照；拿不到电感参照退回排除法，不唯一按 `invalid_input` 降级报错
- 回路类型推断优先级：显式 `kind` → 外层嵌套展开注入 → 按键推断（`input_caps` 优先），修 `input + inductor` 被误判输出
- 出口目录名与工程标识解耦：目录名回退 `roles.project` → 路径 stem → uuid 前 8 位；完整路径 / uuid 保留进行表与 manifest，不进目录名；case 补 `id` 回退
- 输入侧 `inductor` 升为 SW 反查参照（与 `sw_net` 二选一），仅作反查、不进入输入回路段/桥接；无电感参照且排除法不唯一时，`invalid_input` 报错点名"补 inductor 或显式 sw_net"并列候选
- 出口 `metrics.csv` 补 `project_name` 列，与 `metrics.json` 标量列一一对应；新增 `examples/roles_opt_board.json` 位号级样板（只含位号与板厚，不含网络名）

## v0.4.0 · 2026-12-22 · 出口按工程自包含目录 + 纯图全貌图

- `export` 出口改为单工程自包含目录：`<project>/metrics.json|metrics.csv|manifest.json` + 本工程主回路 SVG；跨工程合成表交上游，内核不持有跨工程状态、不合并
- 重跑归档：工程根目录始终为最新一套，上一套产物移入 `<project>/<YYYYMMDDHHMMSS>/` 时间戳子目录
- SVG 文件名去工程前缀：`<dcdc>_<kind>_<cap>.svg`，工程名由所在目录承载
- 全貌图 `board_svg` 改纯图：摘除顶部标题与底部回路长/面积/孔数/绕本体状态信息行，保留底图、禁区凸包、主/候选包络与边线、锚点圆点、器件位号标签
- 边线沿内核绕行折线 `edge_paths` 逐段分色绘制，修正"填充面绕开禁区、边线仍锚点直连压禁区"的口径不一致；未穿禁区的边回退两端直连
- 行表不导出"绕/不绕"展示文字列；`blocked_bodies` 原始穿禁区明细仍随 `metrics.json` 行透传，供 diff / 内部排查
- 内核出口补 `edge_paths`（主回路 + 候选透传）；示意版 `loop_svg` 仅保留给旧 `svg` 子命令
- 板厚取值兜底：显式参数 → `roles.board_thickness_mm` → `board.board_thickness_mm` → 缺省 0.0；主回路 + 候选出口补 `thickness_missing` 标记（孔数 > 0 而板厚空 / ≤ 0），垂直段独立出口 `via_vdrop_mm`
- `g1_diff` 补板厚缺失硬校验：任一侧孔数 > 0 且板厚空 / ≤ 0 → `comparable=false`，`mismatches=thickness_missing`；两侧同时缺同样触发，不因"两边都缺"放行
- `g1_diff` 出口补 `delta_pct`：`(b − a) / a`，分母取 A 侧原值，A 为 0 / 空留 `null`；阻断行 `delta` / `delta_pct` / `direction` 整组清空
- 行记录（`metrics.json` / `metrics.csv`）补 `via_vdrop_mm`（垂直段）与 `thickness_missing`（板厚缺失标记）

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
