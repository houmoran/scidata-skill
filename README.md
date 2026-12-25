# scid — 科研数据分析 Skill

**给出结果，也保留计算依据。**

一个纯标准库的科研数据分析 Skill：读平台下发的 `case.json` 与 `output_contract`，按数据字典与清洗工单，把一份带缺失、异常、重复、单位混乱的脏表，做成可直接支撑下游统计的干净表，跑先验假设检验的统计推断，出发表级 SVG 图件，并交付一份**每个数字都能回查**的质量报告。

```bash
python scripts/run.py --case /input/case.json --out /app/output
```

无需 `pip install`，无需联网。退出码 `0` 完整 / `1` 部分（限制已写明）/ `2` 致命。

---

## 它解决什么问题

科研数据处理里真正高频、真正会被审稿人和同事挑出来的，不是「会不会写代码」，而是：

| 典型失败 | 本 Skill 的做法 |
|-|-|
| 缺失值按列均值一填了事，把「未检测」和「检测为 0」混为一谈 | 把缺失拆成 `not_measured` / `entry_missing`（`-999` 哨兵）/ `below_lod`（左删失）三类，各给不同处置，每类列出受影响行号 |
| 低于检出限写成 0，均值系统性偏低 | 保留左删失标记，该字段统计显式排除，绝不写 0 |
| 去重只删整行相同，近似重复留在表里 | 按真实主键 + 归一化（大小写/空白/单位写法/`.0`）识别，明确保留哪条及依据 |
| 异常值拍脑袋剔除或盖帽 | 物理上下限（来自字典）优先判 `drop`；分布诊断只 `flag` 保留，理由逐条写出 |
| 单位换算静默丢精度 | 换算到字典声明的规范单位，记录 `factor` 与 `inverse_factor`，可逆；换算表外的单位**拒绝猜** |
| 质量报告数字与结果表对不上 | 报告数字全部从结果表取值；渲染后**反向解析报告文本**回查每个数字，查不到即判缺陷 |
| 三组数据塞进两样本 t 检验；正态性从没检验 | 先验正态性 + 方差齐性，再选方法；三组走 ANOVA/Kruskal-Wallis；任一组 n<3 拒绝出检验 |
| 只有 p 值，没有效应量、没有区间 | 每个检验附效应量 + 区间 + 显式判读档位（Cohen 1988）；整族一次性多重比较校正，校正后 p 是唯一该引用的 |
| 图表类型与数据结构不匹配 | `recommend_chart()` 给出选型理由与被否决的备选；饼图 >4 类、双轴、连续变量柱状图直接拒绝 |
| 输出字段写死，平台契约一变就漏字段 | 契约从 `case.json` 读；没真产出的字段显式标 `not_produced`；`all_present` 永远是算出来的 |

---

## 30 秒验证

```bash
python tests/test_pipeline.py      # 端到端：3 个 fixture，覆盖编码/分隔符/哨兵/重复/单位
python tests/inject_contract.py    # 契约注入：证明字段是读来的，不是写死的
python tests/test_stats_core.py    # 统计引擎：分布函数精度 + 统计正确性
python tests/test_svgplot.py       # 图件引擎：SVG 结构 + 可渲染性
python tests/test_negative.py      # 故障注入：坏 case.json、截断行、非法字节、输出目录复用
```

全部 `PASS` 才返回 0，可直接当 CI 闸门。

---

## 产物

```
result.json          结构化结果，满足 output_contract 全部字段
report.md            分析报告，数字已逐一对齐 result.json
quality_report.md    字段级质量报告，数字已对齐清洗后的表
tables/cleaned.csv   清洗后的表
tables/quality.csv   字段级质量表（机器可读）
tables/rules.csv     规则表：每条规则、影响的记录、依据
figures/*.svg        发表级 SVG 图件
logs/run.log         运行日志
provenance.json      输入哈希、编码判定、随机种子、环境
```

---

## 它不做什么（重要）

- **不预测分数**。本 Skill 保证自己的数字可复算、规则可审计；组织方的金标准与判分器不可获取，不声称与之对齐。
- **不做回归建模、混合效应、生存分析**。超出范围时写进 `uncertainty`，不用一个看起来像结果的数字掩盖。
- **不做实验设计与样本量估算**。事后功效只作参考并标注为事后量。
- **单位换算表有限**（浓度/质量/长度/时间/温度/百分比）。`mol/L` 需要摩尔质量，**拒绝执行并记录**。
- **不推断总体**。某字段缺失率 > 40% 时，其统计量只描述已观测值。
- **不做 OCR/PDF 抽取**。材料无文本层时如实报告「无法读取表格」，不编造。
- **图件是 SVG**（矢量源）。平台如要求 PNG，由平台侧渲染器转换。

完整限制清单见 `SKILL.md` §10。

---

## 为什么全是标准库

判分侧复算时不会因为「本机没装 scipy / matplotlib」而失败。统计引擎自带正则化不完全 beta/gamma、Lentz 连分式、Lanczos log-gamma；图件引擎直接输出 SVG 字符串。依赖为零，结果就只取决于代码，不取决于环境。

---

## 与基线的对照

```bash
python benchmark/compare.py --evidence
```

四档条件、同一检查器（naive / middle / strong / 本 Skill）：

| fixture | naive | middle | strong | skill | 范围内 |
|-|-|-|-|-|-|
| case_a | 0 | 2 | 1 | 6 | 6 |
| case_b | 0 | 0 | 0 | 5 | 5 |
| case_c | 0 | 0 | 1 | 5 | 5 |
| case_d | 0 | 2 | 1 | 10 | 10 |
| **合计** | **0** | **4** | **3** | **26** | **26** |

`middle` 读字典与契约但只用弱规则，用来排除「增益靠 naive 必败」的质疑；`strong` 是合格通用
pandas 流程。真实数据运行（UCI Wine）与稳定性实测在同一命令生成的 `benchmark/evidence/runs.md` 里。

---

## 集成到其他项目（30 行示例）

本 Skill 是一个普通 Python 包：`scripts/` 放到目标项目的任意位置，调用 `run.py` 即可。
不需要安装、不需要联网、没有随机性。

```python
# 在别的项目里调用：把一份脏表做成可复核结果
import json, subprocess, sys, pathlib

SKILL = pathlib.Path("vendor/scidata")          # 本包的根目录
case = {
    "case_id": "my-project-001",
    "output_contract": {"required_fields":
                        ["case_id", "status", "main_result", "uncertainty"]},
    "key_fields": ["sample_id"],                # 主键；不确定就省略，让 Skill 自己判断
}
pathlib.Path("input").mkdir(exist_ok=True)
pathlib.Path("input/case.json").write_text(json.dumps(case), "utf-8")

proc = subprocess.run(
    [sys.executable, str(SKILL / "scripts/run.py"),
     "--case", "input/case.json", "--out", "output"],
    capture_output=True, text=True)
print(proc.returncode)                          # 0 完整 / 1 部分 / 2 致命
result = json.loads(pathlib.Path("output/result.json").read_text("utf-8"))
print(result["status"], result["contract_coverage"]["all_present"])
```

作为 Agent 的 Skill 使用（例如在本仓库的 agent preset 里）：

```yaml
skills:
  - path: vendor/scidata/SKILL.md      # 入口即 SKILL.md，frontmatter 已含 name/description
```

数据字典可选。没有字典时，单位与合法范围会从表格自带的 `unit` 列和取值分布推断，
并把推断记进 `uncertainty`；有字典时以字典为准（两者冲突时保留字典值并记录冲突）。

**最小验收**：`python tests/test_pipeline.py` 与 `python tests/inject_contract.py`
全绿，即说明这个包在目标机器上可以正常工作。
