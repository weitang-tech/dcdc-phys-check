# 变更记录

格式：`版本 · 日期 · 内容`。规则集改动单独标注，因为改规则会影响已发布结论的可比性。

## v0.1.0 · 2026-12-18 · 骨架

- 建立仓库结构：`src/dcdc_phys_check/{cli,model,adapter,engine,metrics,report}`、`tests/{unit,fixtures,e2e}`、`examples/`、`docs/`
- 定稿规则集 `rules/checks.yaml`：G1–G8 共八项，判据分 structural / numeric 两类
- 数值判据阈值暂全部未标定，verdict 输出 `INFO`（原则：未标定项不得伪装成 PASS）
- 许可定为 Apache-2.0
