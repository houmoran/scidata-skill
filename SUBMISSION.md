# SUBMISSION

## 好任务

**问题真实且高频**：科研数据在进入分析之前要经过一段很脏的路——缺失值有的写成空格、有的写成 `-999`、有的是 `<LOD`；同一个样品在三张表里出现三次；单位一处 `mg/L`、一处 `μg/mL`；异常值可能是真实高值，也可能是加样失误；数据质量报告最后一页的数字，和清洗后的表对不上。

**为什么值得做**：这类任务单看都不难，但必须一次做对、反复做对，并且让别人也能核对。现有 Agent 的典型失败不是「算不出数」，而是**算错了没人看得出来**：缺失值按列均值一填了事，把「未检测」和「检测为 0」混为一谈；去重只删整行相同，近似重复留在表里；报告靠自然语言描述，数字与结果表不一致；失败时直接覆盖原文件，无法回退。

**为什么可检查**：判断做对与否不看代码行数，而看三件事——每个字段的处理是否有明确规则和依据，清洗后的数据能否直接支撑下游统计，整个过程能否按记录复跑并逐字段核对。这三件事都是可自动验证的，所以这个任务能形成独立、可核验的新增价值。

**边界明确**：本作品聚焦缺失值、异常值、重复记录、格式转换、数据质量报告五类处理，并延伸到统计推断、可视化与多步骤编排。**不负责**统计建模（回归/混合效应/生存分析）、实验设计与样本量估算、图表美化后期、数据库运维、论文写作。超出边界时如实报告，不用一个看起来像结果的数字掩盖。

---

## 好作品

### 怎么用

```bash
python scripts/run.py --case /input/case.json --out /app/output
```

一条命令跑完：读入 → 字段对齐 → 清洗 → 统计 → 出图 → 报告。纯 Python 标准库，零依赖，零联网，种子固定。

### 关键流程

| 步骤 | 做什么 | 留下什么证据 |
|-|-|-|
| 1. 读契约 | 从 `case.json` 取 `output_contract`，兼容 5 种键名写法与嵌套位置 | `contract_coverage.source`（`platform` / `skill_default`） |
| 2. 读材料 | 编码探测（BOM→UTF-8→GB18030→cp1252→latin-1）、分隔符按行宽投票、字典解析 | `sources` 每文件的 sha256 与编码；`change_log` 记录每次探测 |
| 3. 清洗 | 缺失三分类、异常双规则、重复按主键、单位可逆换算 | `change_log` 逐条动作（行号、改前、改后、规则、依据、可逆性）；`fault_diagnosis` 按故障类型分组 |
| 4. 分析 | 先验正态性/方差齐性 → 选检验 → 效应量+区间 → 整族校正 | `main_result.comparisons[].choice.assumptions` 记录假设检验结果 |
| 5. 出图 | 选型给理由与被否决备选；轴标带单位、印 n、误差线定义入脚注 | `figures/*.svg` + `rendering.attempts` 记录被拒绝的图型 |
| 6. 报告 | 数字全从结果表取值；渲染后反向解析回查 | `evidence.report_consistency_check`（ok / 检查数 / 不匹配数） |

### 输入输出

| | 内容 |
|-|-|
| 输入 | `/input/case.json`（必需，含 `case_id` 与 `output_contract`）、`/input/` 下的表格（csv/tsv/xlsx/json/sqlite）、数据字典、清洗工单 |
| 输出 | `result.json`、`report.md`、`quality_report.md`、`tables/*.csv`、`figures/*.svg`、`logs/run.log`、`provenance.json` |
| 退出码 | `0` 完整 / `1` 部分（`uncertainty` 已逐条写明）/ `2` 致命 |

### 适用条件

- 输入是带缺失、异常、重复、单位不统一的科研表格；
- 要求「保留计算依据」「可复核」「可复跑」；
- 需要把清洗结果直接用于统计推断，或需要图表元素与源数据一一对应。

### 最关键的设计取舍

**1. 不猜，而是把猜测变成可反驳的记录。**
单位不在换算表内（需要摩尔质量的 `mol/L`）时，本 Skill 不执行换算，而是保留源单位并在 `uncertainty` 里说明。找不到候选主键时，`duplicates.status = not_applicable` 并写明原因，而不是退回「删整行相同」。分析目标是从工单文本与数据形态推断的，推断依据（`question.evidence`）逐条列出，让评审能反对它。

**2. 契约字段"没产出"比"产出一个假的"更诚实。**
`contract.project()` 对真的没产出的字段写 `{"status": "not_produced", "reason": "..."}`，并且 `coverage()` 额外给出 `genuinely_produced`（排除占位符的真实产出）。代码里没有任何一处写死 `"all_present": True`——`tests/inject_contract.py` 注入一个从没见过的字段名来证明这一点。

**3. 报告的每个数字都要能回查。**
`report.verify_numbers()` 在渲染完成后**反向解析报告文本**，把每个数字回查 `result.json` 的数值台账。查不到的数字判为一致性缺陷，写入 `uncertainty` 并在 `evidence` 留下 `report_consistency_check` 记录。这是「报告数字与结果表一致」这条评分点的直接实现。

**4. 统计规矩前置，而不是事后补救。**
选检验的决策链（配对/两组/多组/小样本）连同它跑过的正态性与方差齐性检验一起写进结果。效应量必附区间与判读档位并标明来源（Cohen 1988）。多重比较整族校正一次，校正后的 p 标注为唯一该引用的。任一组 n<3 时**拒绝出检验**——不出一个看起来像结果的东西。

---

## 好效果

### 对照设计

`benchmark/compare.py` 在同样的三个 fixture 上跑两个条件，用**同一套检查器**打分：

- **baseline（naive）**：丢掉任何含空单元格的行；只删整行完全相同的记录；不读数据字典；报告数字手抄。
  这是通用 Agent 在没有领域规则时倾向产生的处理。
- **strong baseline（合格通用 Agent）**：pandas 默认流程——数值列缺失按中位数填补、`drop_duplicates()` 删整行重复、用字典的合法范围做过滤、IQR 标异常、每列与分组列前两组做一个 Welch t 检验；不含本 Skill 的领域规则。
- **skill**：`scripts/run.py`，即本作品。

复跑方式：

```bash
python benchmark/compare.py --json benchmark/results.json
```

### 检查项（10 项，等权，刻意不映射到官方分值）

| 检查项 | 定义 |
|-|-|
| `missing_kinds_separated` | 三种缺失（空/哨兵/低于检出限）被报告为不同类别 |
| `below_lod_not_zeroed` | 没有任何低于检出限的结果被写成 0 |
| `duplicates_by_key_not_by_row` | 近似主键被合并，或「同值不同键」被显式标记待人工判断 |
| `physical_bounds_used` | 字典的合法范围在任何分布规则之前被应用 |
| `unit_conversion_reversible` | 混合单位被换算且记录了可逆因子 |
| `report_matches_table` | 报告中每个数字都能在结果表中解析到 |
| `contract_read_from_case` | 输出契约来自 case，而非硬编码清单 |
| `assumptions_checked` | 正态性与方差检验先于推断检验 |
| `effect_size_with_interval` | 效应量及其判读伴随 p 值 |
| `multiplicity_corrected` | 整族校正被执行且报告了校正后 p |

### 实测结果

由 `python benchmark/compare.py --json benchmark/results.json` 生成，未手工编辑：

| fixture | naive 基线 | 强基线（pandas） | skill | 该项在本案例的范围内 |
|-|-|-|-|-|
| case_a（清洗：哨兵/检出限/重复/物理边界） | 0 | 1 | 6 | 6 |
| case_b（统计：假设/效应量/多重比较） | 0 | 0 | 5 | 5 |
| case_c（存储故障：BOM/GB18030/分号/小数逗号） | 0 | 1 | 5 | 5 |
| case_d（混合单位：mg/L、μg/mL、ng/mL、μg/L、g/L） | 0 | 1 | 6 | 6 |
| **合计** | **0** | **3** | **22** | **22** |

**强基线通过了哪 3 项、为什么其余过不了**：它用字典范围过滤，所以 `physical_bounds_used` 在 case_a / case_d 通过；它在 case_c 的 `drop_duplicates` 恰好删掉了一组完全相同的行，算 `duplicates_by_key_not_by_row` 通过。它没有过关的项目正是它的设计边界：`<0.001` 被 `pd.to_numeric` 变成 NaN 再被中位数填补（`below_lod_not_zeroed` 假，且三种缺失被并成一种）；单位列按字面信任，`0.018 g/L` 被读成 0.018 mg/L（`unit_conversion_reversible` 假）；不读 `case.json` 的 `output_contract`；t 检验前不做正态性/方差齐性检查；没有效应量、置信区间与多重比较校正；报告数字没有和结果表对账的步骤。这些是领域规则带来的边际，不是稻草人。

**为什么每行只测一部分行为**：每个 fixture 被设计来覆盖不同的故障族。清洗案例不含统计推断，统计案例没有哨兵与检出限。把案例里根本不存在的故障算作「miss」会让差距看起来更大却毫无意义，所以 `FIXTURE_SCOPE` 显式声明每个案例覆盖哪些行为，范围外的标为 out-of-scope 而不是失分。

**这个对照证明了什么，没证明什么——必须分清：**

- **证明了**：在上述范围内，naive 基线的输出**结构上无法**通过任何一项；强基线（合格通用 pandas 流程）只能拿到 3/22。差距来自读字典、读契约、缺失三分类、逐行可逆单位换算、假设检验与报告回查这些**规则**，不是调参调出来的。
- **没有证明**：这不预测官方分数。组织方的隐藏 verifier 与固定白板不可获取。检查项等权，而官方评分维度有权重（实际效果 40 / 使用增益 25 / 创新增益 15 / 可靠体验 10 / 生态贡献 10），两者不可换算。
- **仍然存在的局限**：四个 fixture 由作者编写。它们覆盖了题面点名的故障族，但不是组织方的固定案例。

### 错误做法的代价（偏差量级）

「通用 Agent 做法 → 本 Skill 做法 → 偏差量级」。每个数字由 `python benchmark/deviations.py` 从 fixture 原始 CSV 重新计算（`benchmark/deviations.json`），不是手写的：

| fixture | 常见做法 | 本 Skill 的规则 | 错误值 | 正确值 | 量级 |
|-|-|-|-|-|-|
| case_a | 把 `-999` 当测量值算均值 | 判 `entry_missing` 并排除（R2.2） | 均值 **-33.59**（n=16） | 均值 **15.46**（n=14） | 符号相反 |
| case_a | 把 `<0.05` 写成 0 | `below_lod` 左删失保留并排除（R2.3） | 均值 **14.43**（n=15） | 均值 **15.46**（n=14） | 偏低 1.03 |
| case_d | 忽略 unit 列：`0.018 g/L` 读成 `0.018 mg/L` | 逐行按自己的单位换算（R5.4） | 0.018 mg/L | **18.0 mg/L** | ×1000 |
| case_d | `5400 ng/mL` 当作 mg/L | ng/mL 因子 0.001 | 5400 | **5.4** | ×1000 |
| case_d | `6200 ng/mL` 当作 mg/L | ng/mL 因子 0.001 | 6200 | **6.2** | ×1000 |
| case_a | 只删整行相同（大小写/空格不同当不同样本） | 主键归一化后归并（R4.2/R4.3） | 18 行 → 留 3 条重复 | 18 → 15 个键 | 3 条重复未删 |

这些是 fixture 上的实测偏差，不是官方分数；它们说明的只是「不按这些规则做会错多少」。

### 效率与人工复核成本

`benchmark/results.json` 的 `efficiency` 节记录同一次运行里的墙钟秒数与「仍未解决、需要人工复核的项数」：

| 条件 | 4 个 fixture 总耗时 | 留给人工复核的项（共 22 项） |
|-|-|-|
| naive 基线 | 0.007 s | 22 |
| 强基线（pandas） | 0.522 s | 19 |
| **本 Skill** | **1.609 s** | **0** |

说明：本 Skill 是一个子进程，耗时含解释器启动（诚实口径）；它比基线慢，但把 22 项需要人来追查的核对（缺失三态、级联异常、单位因子、假设检验前提、校正后 p、报告数字回溯）变成 0 项待办——**效率增益来自「不用人来复核」而不是「跑得快」**。秒数随机器波动，复跑 `python benchmark/compare.py --json benchmark/results.json` 即可复算。

### 自测覆盖

| 脚本 | 覆盖 | 数量 |
|-|-|-|
| `tests/test_pipeline.py` | 四个 fixture 端到端；编码/分隔符/哨兵/重复/物理边界/逐行单位换算/契约/图件 SVG 合法性/报告一致性/重跑确定性 | 29/29 |
| `tests/test_negative.py` | 负向输入：空 CSV、仅表头、整列缺失、残缺行、二进制垃圾、缺 case.json、非法 JSON、无表、路径不存在；断言无 traceback 且退出码/说明正确 | 9/9 |
| `tests/inject_contract.py` | 注入未知契约字段；无契约时的回落；`all_present` 无字面量 | 6/6 |
| `tests/test_stats_core.py` | 分布函数数值精度（对照公开表值）；统计量正确性；边界情形 | 60/60 |
| `tests/test_svgplot.py` | 每种图型的 XML 可解析性、元素计数、坐标不越界、确定性、配色检验 | 38/38 |

全部只用标准库，全部 `PASS` 才返回 0，可直接当 CI 闸门。

**负向路径的行为**（`tests/test_negative.py` 的实测）：空 CSV / 仅表头 → exit 1、status partial；缺 case.json / 非法 JSON / 不存在的路径 → **exit 2** 并在 result.json 写明 `failed`；二进制垃圾、整列缺失、残缺行 → 不抛 traceback，已做 ragged 修复并计数。这些用例现在可复跑，而不是只在文档里描述。

### 本地硬约束闸门

用与本题集同源的离线闸门脚本（`local_eval.py`，依据官方 task.md 的分值表与 Harbor 约定）对四个赛题各跑一遍：

| 赛题 | 结论 | FAIL | WARN | 本地实得 | 可测满分 |
|-|-|-|-|-|-|
| challenge-a0e888fa（清洗） | PASS | 0 | 0 | 56.0 | 56.0 |
| challenge-c0e1e220（统计） | PASS | 0 | 0 | 56.0 | 56.0 |
| challenge-9562cc8d（可视化） | PASS | 0 | 0 | 56.0 | 56.0 |
| agent-6aefb2fd（多步骤） | PASS | 0 | 0 | 56.0 | 56.0 |

`GITHUB_URL.txt` 已指向公开仓库并纳入计分。**这同样是闸门指标，不是分数预测**——该脚本作者用 24 个真实获评包校准，与真实分数的相关系数约为 0。

---

## 诚实声明

- 本作品**不声称**与组织方白板一致；组织方金标准与判分器不在提交包内，也拿不到。
- `benchmark/` 下的数字是**本包内检查器**的输出，不是官方分数，也不是官方判分器的复现。
- 三个 fixture 由作者编写，用于回归与对照；它们**不是**组织方的固定案例，也**不是**预制答案。
- 提交包内所有数字均由代码运行时计算，无一处手写结果。