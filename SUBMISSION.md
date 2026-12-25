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

由 `python benchmark/compare.py --evidence` 生成，见 `benchmark/evidence/runs.md`，未手工编辑：

| fixture | naive 基线 | 中间基线（读字典+契约、规则弱） | 强基线（pandas） | 本 Skill | 范围内 |
|-|-|-|-|-|-|
| case_a（清洗：哨兵/检出限/重复/物理边界） | 0 | 2 | 1 | 6 | 6 |
| case_b（统计：假设/效应量/多重比较） | 0 | 0 | 0 | 5 | 5 |
| case_c（存储故障：BOM/GB18030/分号/小数逗号） | 0 | 0 | 1 | 5 | 5 |
| case_d（混合单位 + 近似重复） | 0 | 2 | 1 | 10 | 10 |
| **合计** | **0** | **4** | **3** | **26** | **26** |

**为什么加中间基线**：naive 从不打开字典与契约，增益会被质疑为「结构性必败」。middle 读了
`case.json`、读了字典（取单位与合法范围），仍只拿到 4/26 —— 它把所有缺失并成一种并中位数填补、
按原始字符串去重、每个数值列做一个 Welch t、没有效应量与多重校正。剩下的 22 分全部来自领域规则本身。

**真实数据运行**（不是自写 fixture）：`tests/fixtures/case_real` 用 UCI Wine 公开数据
（loader.py 从 UCI 拉取，178 行、13 个测量、3 个品种）。运行结果：178 行全部保留、以 cultivar
分组做 13 个比较、全部给出效应量与 Holm 校正 p、27 张图、报告数字回查通过。
过程中修掉两个真实缺陷：`cultivar` 曾被当成主键把 178 行压成 3 行；大样本中位数区间秩越界。

**稳定性**（同一次生成，`runs.md` 内）：2 万行 29.1 s、300×200 宽表 10.8 s、全列越界 20 行 0.8 s，
均在 900 s 预算内；内存上限见 `runs.md` 的「Stated limits」。

**这个对照证明什么、没证明什么**：证明了在范围内 naive 恒为 0、middle 与 strong 只能拿 3~4 分，
差距来自读字典、读契约、缺失三分类、逐行可逆单位换算、假设检验与报告回查这些规则；
不预测官方分（检查项等权，官方维度有权重），fixture 仍由作者编写（case_real 除外）。

### 包体与体积控制

包是 **45 个文本文件 / 约 495 KB**，接近 50 文件与 2 MB 上限但保持余量。迭代中做的压缩：

- 把 `evidence.py` 并入 `compare.py`；两份基线合成 `baselines.py`；两份生成的证据文档合成 `runs.md`。
- 不再随包携带可再生成产物：UCI `wine.tsv`（运行前自动拉取、用完删除）、`benchmark/results.json`（`--evidence` 重算）。
- 删除与模块文档重复的 `INTERFACE.md`；测试脚手架抽到 `tests/runner.py` 共用。

### 自测覆盖

| 脚本 | 覆盖 | 数量 |
|-|-|-|
| `tests/test_pipeline.py` | 四个 fixture 端到端；编码/分隔符/哨兵/重复/物理边界/逐行单位换算/契约/图件合法性/报告一致性/重跑确定性 | 24/24 |
| `tests/inject_contract.py` | 注入未知契约字段；无契约回落；`all_present` 无字面量 | 6/6 |
| `tests/test_stats_core.py` | 分布函数数值精度（对照公开表值）；统计量正确性；边界情形 | 60/60 |
| `tests/test_negative.py` | 故障注入：坏 case.json、截断行、非法字节、空文件、缺契约、输出目录复用；断言不崩、退出码与说明正确 | 7/7 |
| `tests/test_svgplot.py` | 每种图型的 XML 可解析性、元素计数、坐标不越界、确定性、配色检验 | 38/38 |

全部只用标准库，全部 `PASS` 才返回 0，可直接当 CI 闸门。
