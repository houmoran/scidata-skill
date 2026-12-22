---
name: scid-scientific-data-analysis
description: 面向科研数据的可复核分析 Skill。读取平台下发的 case.json 与 output_contract，按数据字典与清洗工单，对真实脏表完成缺失值分类处置、异常值判定、重复记录识别、格式与单位转换，运行先验假设检验的统计推断并给出效应量与置信区间，绘制发表级 SVG 图件，最后生成数字与结果表逐一对齐的质量报告。当任务要求「给出结果，也保留计算依据」，或需要在一份带缺失、异常、重复与单位混乱的科研数据上做清洗、统计、可视化、多步骤分析或数据库查询时使用。
---

# scid — 科研数据分析 Skill

**一句话定位**：把「跑出一串数字」变成「跑出一串数字、并证明每个数字是从哪条记录、按哪条规则、经哪步计算得到的」。

本 Skill 覆盖本题集的五个方向：数据清洗与处理、统计分析与结果解读、科研数据可视化、多步骤数据分析、数据库字段查询。它不是一个通用脚手架——它固化了**处理规则**和**证据格式**，这是基础 Agent 最容易漏掉的部分。

---

## 1. 什么时候用这个 Skill

任务里出现下面任一情形，就加载本 Skill：

- 输入是带缺失值、异常值、重复记录、单位不统一的原始科研表格；
- 要求「保留计算依据」「可复核」「可复跑」，而不只是要一个结论；
- 要求把清洗后的数据直接用于统计推断；
- 要求图表元素与源数据一一对应，并能不经二次修补交付；
- 要求把分析结果写进报告，且报告里的数字必须和结果表一致。

**不适用**：实验方案设计、样本量估算、论文写作与投稿排版、数据库运维与权限治理。这些不在本题范围内，遇到时如实说明边界，不要假装完成。

---

## 2. 调用方式

平台在 `/input/case.json` 下发案例，在 `/input/` 提供材料。Skill 以一条命令跑完：

```bash
python scripts/run.py --case /input/case.json --out /app/output
```

也可以直接指向目录：

```bash
python scripts/run.py --case /input --out /app/output
```

只用 Python 标准库，无需 `pip install`，无需联网，无随机性（bootstrap 种子固定为 0）。

退出码：

| 码 | 含义 |
|-|-|
| `0` | 完整完成，`result.json` 已产出，契约字段齐备 |
| `1` | 部分完成，`result.json` 已产出，限制已在 `uncertainty` 中逐条写明 |
| `2` | 致命错误，无法产出结果（例如 case.json 不可读） |

**退出码 1 不是失败**。它表示「该做的做了、能做的做了、没做成的说明白了」。平台侧应按 partial 处理，读取 `uncertainty` 判断哪些结论可用。

---

## 3. 输入

| 输入 | 必需 | 说明 |
|-|-|-|
| `/input/case.json` | 是 | 含 `case_id` 与 `output_contract`；可含 `key_fields`、`workorder`、`input_dir` |
| `/input/` 下的表格 | 视案例 | `.csv` `.tsv` `.xlsx` `.json` `.db`/`.sqlite` |
| 数据字典 | 建议 | 含字段名、单位、合法上下限、角色；用于单位换算与物理上下限判定 |
| 清洗工单 / 任务说明 | 建议 | 用于推断分析目标；缺省时按数据形态推断并把推断依据写进结果 |

文件编码由 Skill 自行探测：UTF-8 BOM → UTF-8 → GB18030 → cp1252 → latin-1。分隔符由「行宽一致性」投票决定（`,` `;` `\t` `|`）。**探测过程与结果都会记入 `provenance` 与 `change_log`**，不静默。

---

## 4. 输出

全部落在 `--out` 指定的目录（平台为 `/app/output`，即包内的 `outputs/`）：

```
result.json              结构化结果，满足 output_contract 的全部字段
report.md                分析报告，正文数字已逐一对齐 result.json
quality_report.md        字段级数据质量报告，数字已对齐清洗后的表
tables/cleaned.csv       清洗后的表
tables/quality.csv       字段级质量表（机器可读）
tables/rules.csv         清洗规则表：每条规则、影响的记录、依据
figures/*.svg            发表级 SVG 图件（矢量、可缩放、字体内联）
logs/run.log             运行日志
provenance.json          输入哈希、编码判定、随机种子、运行环境
```

### `result.json` 的结构

顶层字段（契约要求哪个就一定有哪个；契约没要求的也在，不会被裁掉）：

| 字段 | 内容 |
|-|-|
| `case_id` | 从 case.json 读取，不是文件名猜的 |
| `status` | `ok` / `partial` / `failed` |
| `main_result` | 清洗表、描述统计、检验结果、图表索引 |
| `sources` | 每个输入文件：相对路径、字节数、编码、sha256 前 16 位、角色 |
| `evidence` | 规则表、质量表、日志、图件、报告一致性自检结果 |
| `change_log` | **每一步清洗动作**：序号、类型、字段、受影响行号、改前、改后、规则、依据、是否可逆 |
| `uncertainty` | 逐条不确定性：小样本、缺失率过高、单位无法换算、检验前提不成立…… |
| `fault_diagnosis` | 按故障类型分组的记录级清单：`not_measured` / `entry_missing` / `below_lod` / `outlier` / `duplicate` / `unit_conversion` |
| `provenance` | 输入哈希、契约来源、运行环境、耗时、随机种子 |
| `contract_coverage` | 契约字段、已产出、缺失、`all_present`（**实算**）、`genuinely_produced` |

---

## 5. 五类处理各自怎么做（这是得分核心）

### 5.1 缺失值：三种缺失不能混为一谈

这是本 Skill 与基础 Agent 最大的差异点。空单元格、`-999`、`<LOD` 在语义上是三件事：

| 类型 | 识别 | 处置 | 为什么 |
|-|-|-|-|
| `not_measured` | 空、`NA`、`N/A`、`未检测`、`-`、`null` | 未检出限标记时按规则填补；否则留空并计为未观测 | 没有观测，不等于观测到 0 |
| `entry_missing` | `-999` `-9999` `9999` 等哨兵值 | **先剔除哨兵**，再按缺失处理 | 哨兵是一个占位符，不是测量值；直接参与均值会毁掉整个统计量 |
| `below_lod` | `<0.05` `<LOD` `ND` `n.d.` `未检出` | **保留左删失标记，不写 0，不当缺失删** | 真实值落在 `[0, LOD)`；写 0 会让均值系统性偏低、写缺失会丢样本 |

填补决策表（外置、可审计，写在 `change_log` 里）：

| 条件 | 动作 | 依据 |
|-|-|-|
| 缺失率 ≥ 40% | `do_not_impute`，列标记为不可用于推断 | 填补 40% 会让填补值主导统计量 |
| 存在 `below_lod` | `left_censored`，保留标记并从该字段统计中显式排除 | 左删失是区间信息，不是点信息 |
| 二值/标志字段 | 取众数 | 众数保持边际比例 |
| 连续、缺失率 ≤ 10%、\|偏度\| ≤ 1 | 均值填补 | 近对称列上均值填补不引入偏差 |
| 其余（偏态、分类、重度缺失） | 中位数填补 | 中位数对该列呈现的偏态与异常稳健 |

每一类缺失的**行号清单**都写进 `fault_diagnosis`，不是只给一个计数。

### 5.2 异常值：物理上下限优先，分布诊断其次

两条规则**同时**跑，但判定优先级不同：

1. **物理边界**（来自数据字典 `valid_min`/`valid_max`）——越界即 `drop`，理由是「该字段自己的单位与量程不允许这个值」。不盖帽，因为盖帽会把一个不可能的数留在边界上。
2. **分布诊断**（Tukey 1.5×IQR 栅栏 + 修正 z 分数 `0.6745(x−median)/MAD > 3.5`）——只 `keep_and_flag`。理由写在 `change_log`：正偏字段里的大值可能是真实高值，剔除它会静默改变样本定义；标记后保留，让分析者能做敏感性重跑。
3. `n < 8` 时分布规则不可靠 → 一律只标记不剔除。

保留/剔除/盖帽的理由逐条写出，不是给一个 `is_outlier` 布尔值。

### 5.3 重复记录：按真实主键，不按整行相同

- 主键来自 `case.json` 的 `key_fields`，或数据字典里 `role: key` 的字段，或从字段名与取值分布推断（含 `id`/`sample`/`subject` 或**取值形态**：短文本、近乎全部互异的列）。中文表头的 `样品编号` 没有拉丁字母提示，靠取值形态同样能识别。
- **近似重复**在比较前做归一化：大小写、空白、连字符/下划线、`μg`/`ug`/`µg` 写法、`/` 两侧空格、整数尾部 `.0`。所以 `AB-1001`、`ab-1001 `、`AB 1001` 是同一个键。
- 保留规则明确：**非空字段最多的记录存活**；并列时取物理边界内的那条；再并列取输入顺序靠前的。每条被丢弃的记录都记录「它与存活记录在哪些字段上不一致」。
- **「同值不同键」不等于重复**：两个不同编号恰好测出同一个数值，可能是真实的两个样本，也可能是录入串行。本 Skill **不合并**它们（合并会删掉一条真实观测），而是作为 `value_twin` 显式标记、列出各自的键值、写进 `uncertainty`，把判断留给人工。这是「不静默修改或掩盖异常」的直接落实。

### 5.4 格式与单位：可逆，留映射表

- 数字解析覆盖：科学计数法、千分位逗号、**小数逗号**、全角数字、Unicode 负号、`>=`/`~` 比较符、单位后缀、两端空格。每种转换都在 `change_log` 里写明。
- **小数逗号只在分隔符是 `;`/`\t`/`|` 时启用**：`23,4` 在分号表里是 23.4；同样的字符串在逗号表里与千分位不可区分，此时**拒绝按小数解析并报为不可解析**，不猜。
- 单位来源有两处，本 Skill 都用：数据字典声明的单位，以及表格自带的 `unit`/`单位` 列。两者冲突时用表格的值并把冲突记进 `uncertainty`，不静默覆盖。
- **只对真正混用的列做换算**：一个始终以 `ng/mL` 记录的列不需要被改名成该量纲的规范单位——那会改动每个数字却不改变任何结论，还让表更难读。题面点名的故障是「一处 mg/L、一处 μg/mL」，所以换算只在同一字段出现多种单位时执行，并把 `factor`/`inverse_factor` 一并记下，保证可逆。
- **混合单位按「每一行自己的单位」换算**（不是取整列最常见的那个）。`unit` 列的每一行查自己的因子换到规范单位（如 `0.018 g/L` → `18.0 mg/L`，`5400 ng/mL` → `5.4 mg/L`），`unit_report` 里保留 `factors`/`inverse_factors` 与每行的 `row_units`；被换算的行，`unit` 标签同步改成规范单位（否则 `5.4 ng/mL` 会被误读）——原单位留在 `change_log` 的 `before` 里。
- **先换算、后判边界**：字典的物理上下限是用规范单位写的，所以单位换算在 profile 与异常判定之前完成；否则拿 `μg/L` 的值和 `mg/L` 的边界比，会误伤真实观测。
- 单位不在换算表内（例如需要摩尔质量的 `mol/L`）→ **不猜**，保留源单位并在 `uncertainty` 里说明。

### 5.5 质量报告：数字必须与结果表一致

这是 `report.py` 的硬约束：

- 报告正文里出现的每个数字，都从 `result.json` 的同一个对象取值，**没有一个是手写的**；
- 渲染完成后，`verify_numbers()` **反向解析报告文本**，把每个数字回查结果表；查不到的数字判为一致性缺陷，写入 `uncertainty` 并在 `evidence` 里留下 `report_consistency_check` 记录。
- 字段级质量表（缺失率、异常条数、重复组数、转换记录）由清洗记录**重算**，不是转抄。

---

## 6. 统计推断的规矩

`scripts/scid/stats_core.py` 自带全部分布函数（正则化不完全 beta/gamma、Lentz 连分式、Lanczos log-gamma），**不依赖 scipy**。所以判分侧复算时不会因为「本机没装包」而失败。

每个检验都遵守同一套顺序：**先验假设 → 再选方法 → 报统计量 → 报效应量与区间 → 报校正后的 p**。

选检验的决策链（写进结果，可被反驳）：

1. 配对设计且 n ≥ 12 → 差值通过正态性 → 配对 t；否则 Wilcoxon 符号秩。
2. 两组：各组正态性 → Brown-Forsythe Levene 方差齐性 → 都过 → 合并方差 t；仅正态但方差不齐 → Welch t；否则 Mann-Whitney U。
3. 三组及以上：全正态且方差齐 → 单因素 ANOVA；否则 Kruskal-Wallis。
4. 任一组 n < 3 → **拒绝出检验**，写明理由，不硬算。

效应量必附区间与判读档位（Cohen 1988 阈值明写来源）：
均值差类用 Cohen's d / Hedges' g（含校正因子公式）＋ 非中心 t 或大样本近似区间（`method` 字段说明用了哪个）；
ANOVA 用 η² 并同时报 ω²（说明 η² 小样本偏大）；
秩检验用 rank-biserial r / ε²；
分类用 Cramér's V，并说明上界受表形约束。

多重比较：整族一次性校正（默认 Holm），**校正后的 p 是唯一该引用的 p**，原始 p 保留但标注。**三组及以上且整体检验显著时，同时给出两两对比**并各自按族校正——「三组有差异」不能回答「哪两组有差异」，而后者才是科研人员要的答案。

每个结论都带一句人话解读，且**区分统计显著与实际意义**，并附三条固定告诫：p<α 不是效应存在的证明；相关系数不是因果；本次检验属于一个族。

---

## 7. 图表

`scripts/scid/svgplot.py` 用纯标准库输出**独立、合法、可缩放**的 SVG（`xmlns`、`viewBox`、字体内联，无外部 CSS/图片/脚本）。

每张图强制满足：

- 轴标目带单位（`Concentration (mg/L)`，不是只写 `mg/L`）；
- 组内印 `n=`；
- 用了误差线，就把误差线含义写进脚注（`Error bars: 95% CI of the mean (t, df=n-1).`）；
- 柱状图**永远从 0 起**，若请求的 `ylim` 不含 0 直接抛错；
- 配色用 Okabe-Ito 色盲安全盘，并检查灰度可辨（`grayscale_ok` 实算 WCAG 对比度）；
- `recommend_chart()` 给出选型理由与**被否决的备选**及否决原因（饼图 >4 类、双轴、连续变量用柱状图，都直接拒绝）。

图型：boxplot、bar_with_error、scatter、line_series、histogram、ecdf、qq_plot、forest、heatmap。

---

## 8. 契约处理（最容易漏的一节）

平台把契约放在 `/input/case.json` 里，**不是提交者自己说了算**：

1. `contract.resolve_contract()` 从 **case 对象**读 `output_contract.required_fields`，兼容 `outputContract` / `delivery_contract` / `result_contract` 以及 `required` / `fields` / `outputs` 等写法，也兼容嵌在 `input`/`inputs`/`case`/`payload` 里的情形。
2. 读不到时，回落到 Skill 自己声明的默认字段集，并**在 `contract_coverage.source` 标为 `skill_default`**，让评审一眼看出这不是平台契约。
3. `contract.project()` 补齐缺字段：**真的没产出的**写成 `{"status": "not_produced", "reason": "..."}`，不伪造内容。
4. `contract.coverage()` 实算 `all_present`，并额外给出 `genuinely_produced`（排除 `not_produced` 占位的真实产出）。

所以 `all_present` 永远是算出来的布尔值，代码里没有任何一处写死 `"all_present": True`。

自检方式（评审可复跑）：

```bash
# 注入一个原包没有的字段，看它是否真的按契约输出
python tests/inject_contract.py
```

该脚本会把 `output_contract.required_fields` 改成一个原包没有的字段名（例如 `provenance_v2`），再跑一遍，检查 `result.json` 是否出现了该字段且被标为 `not_produced`——这证明 Skill 读的是平台契约，而不是一份写死的清单。

---

## 9. 自测与自查

```bash
# 端到端行为测试：四个 fixture 案例，覆盖编码/分隔符/哨兵/重复/单位/契约注入
python tests/test_pipeline.py          # 29 项

# 契约注入测试（证明契约是读来的）
python tests/inject_contract.py        # 6 项

# 统计引擎数值精度与统计正确性
python tests/test_stats_core.py        # 60 项

# SVG 引擎结构与可渲染性
python tests/test_svgplot.py           # 38 项

# 负向输入：空表 / 仅表头 / 整列缺失 / 残缺行 / 二进制垃圾 / case 损坏
python tests/test_negative.py          # 9 项

# 与基线的对照（「增益可验证性」证据），以及错误做法的偏差量级
python benchmark/compare.py --json benchmark/results.json
python benchmark/deviations.py
```

五个测试脚本都只依赖标准库，全部 `PASS` 才返回 0，可直接当 CI 闸门。

已实测的对照结果（由上面那条命令生成，未手工编辑）：

| fixture | naive 基线 | 强基线（pandas 默认流程） | 本 Skill | 该项在本案例的范围内 |
|-|-|-|-|-|
| case_a（清洗） | 0 | 1 | 6 | 6 |
| case_b（统计） | 0 | 0 | 5 | 5 |
| case_c（存储故障） | 0 | 1 | 5 | 5 |
| case_d（混合单位） | 0 | 1 | 6 | 6 |
| 合计 | 0 | 3 | 22 | 22 |

强基线是合格通用 Agent 的 pandas 默认流程（中位数填补、drop_duplicates、字典范围过滤、IQR 异常、Welch t），不含本 Skill 的领域规则；它拿到的 3 分是通用做法确实能覆盖的部分。每个 fixture 只评它被设计来覆盖的故障族；范围外的行为标为 out-of-scope，不计入。

---

## 10. 限制与不确定性（必读）

本 Skill 明确知道自己的边界，并把边界写进输出：

- **不做统计建模与假设检验之外的建模**：不拟合回归模型、不做混合效应、不做生存分析。需要时在 `uncertainty` 里说明「超出本 Skill 范围」。
- **不做实验设计与样本量估算**：事后功效（`power_two_sample`）只作为参考并标注为事后量，不作为设计依据。
- **单位换算表是有限的**：浓度、质量、长度、时间、温度、百分比。`mol/L` 等需要摩尔质量的换算**拒绝执行**并记录，不猜。
- **不推断总体**：当某字段缺失率 > 40%，该字段的统计量只描述已观测值，不代表总体。
- **重复检测依赖可识别的主键**：找不到候选主键时，`duplicates.status = not_applicable` 并说明原因，而不是退回「删整行相同」。
- **物理上下限依赖数据字典**：字典缺失时只用分布诊断，并把「缺少字典」记为不确定性。
- **小样本**：n < 3 的组不出检验；n < 8 的异常值只标记不剔除；正态性检验在 n < 3 时不适用。
- **不保证与组织方白板一致**：组织方的金标准与判分器不可获取，本 Skill 只保证自己的数字可复算、规则可审计。
- **图件是 SVG**：不生成位图。平台如要求 PNG，可由平台侧渲染器转换（SVG 是矢量源）。
- **不做 OCR/PDF 抽取**：若案例材料是 PDF 且无文本层，本 Skill 会如实报告「无法读取表格」，不编造数据。

---

## 11. 目录

```
SKILL.md                      你正在读的文件（入口）
README.md                     给人看的说明与诚实边界
INTERFACE.md                  模块间接口契约（供扩展者）
SUBMISSION.md                 好任务 / 好作品 / 好效果
GITHUB_URL.txt                公开仓库链接
VERSION
scripts/run.py                命令行入口
scripts/scid/contract.py      平台契约解析与覆盖实算
scripts/scid/io.py            编码/分隔符探测、表格与字典读取
scripts/scid/clean.py         五类清洗规则与审计日志
scripts/scid/stats_core.py    纯标准库统计引擎
scripts/scid/svgplot.py       纯标准库 SVG 图件引擎
scripts/scid/analyze.py       多步分析编排与检验选择
scripts/scid/report.py        报告生成与数字一致性自检
tests/                        自测脚本与 fixture 案例
benchmark/                    与基线的对照脚本与结果
```

---

## 12. 给 Agent 的使用提示（触发条件与调用顺序）

当你在解题过程中判断**输入是脏科研表格、且要求可复核**时：

1. 不要先写分析代码。先读 `/input/case.json` 拿到 `output_contract`，再读数据字典与工单。
2. 直接调用 `python scripts/run.py --case /input/case.json --out /app/output`。
3. 读 `/app/output/result.json`：先看 `status` 与 `uncertainty`，再看 `contract_coverage.all_present`，最后看 `main_result`。
4. **不要修改 `result.json` 里的数字**。若发现某步不对，改规则（`scripts/scid/clean.py` 的决策表）或改配置，然后重跑——因为可复跑是本 Skill 的交付物之一。
5. 若案例材料超出本 Skill 边界（例如需要回归建模），如实写进 `uncertainty`，不要用一个看起来像结果的数字掩盖。