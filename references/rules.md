# Cleaning and analysis rules — the normative reference

This document is the **authority** for every decision `scid` makes. The code
implements it; the code is not the specification. If you disagree with a rule,
change this file first and then the code, so the two cannot drift.

Every rule has an id. Every action `scid` takes cites its rule id in
`change_log[].rule`, so a reviewer can trace a row's fate back to this page.

---

## Part 1 — Reading a file

### R1.1 Encoding detection is ordered and recorded

Try in this order, first success wins: UTF-8 BOM → strict UTF-8 → GB18030 →
cp1252 → latin-1 (never fails). The chosen encoding, whether a BOM was present,
and every rejected candidate go into `provenance` and, when informative, into
`change_log`.

**Why ordered rather than sniffed**: a BOM is a declaration, so it outranks any
guess. GB18030 precedes cp1252 because scientific exports from Chinese
instruments are commoner than Western European legacy text in this domain. latin-1
is the floor and is always reported as a fallback, never silently.

### R1.2 A BOM over non-UTF-8 content is a fault, not a preference

A file that begins `EF BB BF` but does not decode as UTF-8 is a *mis-stamped*
file. `scid` strips the BOM, decodes the body with the encoding that works, and
records both facts. It does not re-label the whole file UTF-8.

### R1.3 The delimiter is chosen by row-width agreement

Count the field width of each of the first 40 non-empty lines for `,`, `;`, `\t`,
`|`. Keep the delimiter whose modal width is reproduced by the largest share of
lines, breaking ties on the larger width. Record the winner, the agreement share
and the runner-up.

**Why not `csv.Sniffer` alone**: Sniffer misfires on ragged injected faults, which
are exactly the files this Skill exists for.

### R1.4 Ragged rows are repaired and counted, never dropped

A row shorter than the header is padded with empty fields; a longer one is
truncated. Both are counted into `change_log` with the row numbers.

**Why not drop**: a short row is usually a trailing-delimiter artefact, and a long
row usually has a delimiter inside a free-text field. Dropping either silently
changes the denominator of every later statistic.

### R1.5 Duplicate header names are suffixed, blank headers are named

`value`, `value` become `value`, `value_2`. A blank header becomes `column_<n>`.
Both repairs are recorded, because a later reference to `value` must resolve to a
known column.

---

## Part 2 — Missing values

### R2.1 There are four states, and only one of them is a number

| State | Recognised by | Is a measurement? |
|-|-|-|
| `not_measured` | empty, `NA`, `N/A`, `null`, `-`, `?`, `未检测`, `缺失` | no |
| `entry_missing` | `-999`, `-9999`, `-99999`, `9999`, `99999` | no — a sentinel |
| `below_lod` | `<0.05`, `<LOD`, `<LOQ`, `ND`, `n.d.`, `未检出`, `低于检出限` | yes, but only as an interval |
| `number` | anything that parses to a finite float, including `0` | yes |

**`0` is a measurement.** A measured zero is not a missing code and is never
reclassified.

### R2.2 A sentinel is removed before any statistic sees it

`-999` in a value column is a placeholder written by a logger. It is classified
`entry_missing` and treated exactly as `not_measured` for imputation purposes. It
must never enter a mean, a standard deviation or an outlier rule.

**Why this matters most**: a single `-999` in a column whose values are around 15
drags the mean down by two orders of magnitude and inflates the SD so far that the
real outliers become invisible. This is the single most damaging silent fault in
the fault family, and the reason R2.1 splits the states.

### R2.3 A below-LOD result is left-censored, never zeroed, never deleted

The observation is real: the true value lies in `[0, LOD)`. Therefore
`scid` keeps the row, marks the value `below_lod`, and **excludes it from that
field's descriptive statistics**, counting the exclusion in the quality report.

**Why not 0**: substituting 0 pulls the mean and SD down systematically, and the
error grows with the number of censored results — exactly the case where a
reviewer would trust the number most.

**Why not delete**: deleting a censored result selects on the outcome: the sample
keeps only the values above LOD, so the mean is biased *upward*.

**Why not substitute LOD/2**: defensible only when the LOD is known from the
dictionary and the distribution within `[0, LOD)` is roughly uniform. `scid`
records the censored rows so this substitution can be applied downstream if the
analyst decides it is justified — but does not apply it silently.

### R2.4 The imputation decision table

Applied in this order, first match wins. The rule id is cited on every action.

| Rule | Condition | Action |
|-|-|-|
| R2.4a | missing rate ≥ 40% | `do_not_impute`; column flagged unusable for inference |
| R2.4b | any `below_lod` in the column | `left_censored`; censored rows flagged and excluded |
| R2.4c | field kind is `binary_or_flag` | `group_mode` |
| R2.4d | continuous, rate ≤ 10%, \|skewness\| ≤ 1 | `mean` |
| R2.4e | otherwise | `median` |

### R2.5 Why the threshold is 40%

At 40% missing, an imputed column is more manufactured than observed; a mean over
it describes the imputation model, not the system under study. Below that, the
column still carries more measurement than fill, so a fill is defensible *if* the
fill is stated. The number is a declared policy, not a fitted optimum.

### R2.6 Every fill is reversible

`change_log` records, for every filled row: the row index, the raw cell as it was
read, the value written, the rule id, and the rationale. A reader can therefore
reconstruct the pre-imputation column exactly, which is what makes the fill
auditable rather than merely documented.

---

## Part 3 — Outliers

### R3.1 Physical bounds are checked first and they drop

If the data dictionary declares `valid_min`/`valid_max` for the field, any value
outside that range is impossible under the field's own unit and instrument. It is
**dropped**, not capped.

**Why drop rather than cap**: capping preserves an impossible number at the
boundary and makes it indistinguishable from a real observation at that boundary.
The row is retained in `fault_diagnosis` with its original value, so nothing is
lost — only removed from the analysis table.

### R3.2 Distribution diagnostics only flag

Two diagnostics run and their union is flagged:

* **Tukey fence**: outside `[Q1 − 1.5·IQR, Q3 + 1.5·IQR]`.
* **Modified z-score**: `0.6745·(x − median)/MAD > 3.5`.

The decision is `keep_and_flag`. The value stays in the analysis table and is
flagged for a sensitivity re-run.

**Why not remove**: in a positively skewed field — which most concentration
measurements are — the largest value is often the most informative real
observation. Removing it silently redefines the sample. Flagging keeps the main
analysis faithful to the data while making the sensitivity analysis possible.

### R3.3 Below eight observations, no distribution rule is trusted

With `n < 8`, `keep_and_flag` is applied regardless of the diagnostics, and the
reason is stated. The quartiles and MAD of a handful of points are too unstable to
carry a removal decision.

### R3.4 Capping is available only as a declared override

`scid` does not cap on its own. A workorder may declare a cap; the override is
recorded as `declared policy from the cleaning workorder` with the value, so the
report can distinguish a policy from a finding.

---

## Part 4 — Duplicates

### R4.1 The key is real, not "the row is identical"

A candidate key is a column that is declared in `case.json`, or has
`role: key` in the dictionary, or whose name matches
`(id|key|code|sample|specimen|subject|patient|barcode)` and whose values repeat.

### R4.2 Keys are normalised before comparison

Before comparing, both sides are: lowercased, internal whitespace collapsed,
`_`/`-`/`/` collapsed to a space, `µ`/`μ` folded to `u`, `ug`/`µg` unified,
whitespace around `/` removed, and a trailing `.0` dropped from an integer.

**Why**: `AB-1001`, `ab-1001 ` and `AB 1001` are one sample recorded by three
people. Only string equality would call them different.

### R4.3 The survivor is chosen by a stated rule

Most non-empty fields wins; ties go to the record whose values are inside the
field's physical bounds; remaining ties go to the earlier input row. Each dropped
record is kept in `fault_diagnosis` with the fields on which it disagreed with the
survivor.

**Why completeness first**: a duplicate pair usually differs because one entry was
abandoned mid-transcription. The fuller record is the one that made it through
QC.

### R4.4 No candidate key means no de-duplication

If no column qualifies, `duplicates.status = "not_applicable"` and the reason is
written into the result. `scid` does **not** fall back to deleting byte-identical
rows, because that answers a different question and would look like de-duplication
while leaving every near-duplicate in place.

---

## Part 5 — Numbers, formats and units

### R5.1 Number parsing is declared, not `float()`

Handles: scientific notation, thousands separators (`1,234.5`), full-width digits,
Unicode minus, comparator prefixes (`>=`, `<=`, `~`), a trailing unit suffix
(`12.5 mg/L` → `12.5` plus a unit-map note), surrounding whitespace, and a comma
used as a decimal separator only when the file's delimiter is `;` and no `.`
appears in the field. Every transform is recorded on the row.

### R5.2 A comma decimal separator is inferred from the delimiter, never assumed

When the delimiter is `;`, a value like `23,4` is a decimal comma. When the
delimiter is `,`, the same string cannot be distinguished from a thousands
separator, so it is reported as unparseable rather than guessed.

### R5.3 Units convert to the dictionary's canonical unit, reversibly

Each dimension has one canonical unit (concentration → `mg/L`, mass → `g`,
length → `m`, time → `s`, temperature → `°C`, ratio → `%`). Conversion records
`factor` **and** `inverse_factor` for every unit spelling, so the transform is
exactly invertible.

### R5.4 A per-row unit column is converted row by row, and the label follows the value

If the table has a `unit`/`units`/`单位` column whose values vary (`mg/L` here,
`μg/mL` there, `g/L` elsewhere):

* each value is converted with **its own row's** factor to the canonical unit —
  never with one unit chosen for the whole column;
* `factors` and `inverse_factors` are recorded per unit spelling, and `row_units`
  keeps the original unit of every row, so a converted value can be taken back to
  the number the source reported;
* the unit column is rewritten to the canonical unit for the converted rows: a
  converted number still labelled with its old unit (`5.4 ng/mL` after converting
  to mg/L) would be misread by the next reader;
* a column that is recorded consistently in one unit keeps its own unit — renaming
  it would move every value while changing no conclusion.

**Order matters.** Conversion runs *before* profiling and outlier detection: the
dictionary's physical bounds are stated in the canonical unit, so comparing an
unconverted `μg/L` value with a `mg/L` bound would flag real observations and miss
real outliers.

### R5.5 An unconvertible unit is refused, not guessed

`mol/L` needs a molar mass the case does not supply. `scid` leaves the values in
the source unit and records the ambiguity. It never invents a factor.

### R5.6 A bare quantity name is not a unit error

A field whose dictionary unit is `pH`, `index` or `score` is dimensionless or
already in its own scale. This is not reported as an unconvertible unit, because
there is nothing to convert.

---

## Part 6 — Statistics

### R6.1 Assumptions are checked **before** the test is chosen

The order is fixed: normality → homogeneity → test choice → statistic → effect
size → multiplicity. The assumption results are written into
`comparisons[].choice.assumptions`, so a reviewer can see the test was chosen, not
searched for.

### R6.2 The test decision chain

1. Paired design, n ≥ 12 → differences pass normality → **paired t**; else
   **Wilcoxon signed-rank**.
2. Two groups → each group's normality → **Brown-Forsythe Levene** →
   both normal and equal variance → **pooled t**;
   both normal, unequal variance → **Welch t**;
   otherwise → **Mann-Whitney U**.
3. Three or more groups → all normal and equal variance → **one-way ANOVA**;
   otherwise → **Kruskal-Wallis**.
4. Any group with n < 3 → **no test**; the reason is written and the status is
   `insufficient_data`.

### R6.3 Effect sizes are mandatory and carry a scale

| Design | Effect size | Interval | Interpretation source |
|-|-|-|-|
| two-group mean difference | Cohen's d / Hedges' g | noncentral-t, or the large-sample approximation with `method` stated | Cohen 1988 |
| omnibus means | η² with ω² beside it | none (η² is a sample proportion) | Cohen 1988 |
| rank two-group | rank-biserial r | bootstrap | Cohen 1988 bands |
| rank omnibus | ε² | none | stated as descriptive |
| contingency | Cramér's V | none | bounded by table shape |

η² is reported with ω² because η² is biased upward in small samples; a reader who
sees only η² will overstate the effect.

### R6.4 The p value in prose is the adjusted one

Every family of comparisons is corrected once (default Holm) and both the raw and
the adjusted p are reported. The prose quotes the **adjusted** value, because that
is the one that answers "is this difference real, given how many I looked at".

### R6.5 "Not significant" is not "no effect"

Every interpretation carries three standing caveats: a p above α is not evidence
of no effect; a p below α is not proof of an effect; the effect size and its
interval are the quantities to act on.

---

## Part 7 — Figures

### R7.1 The chart is chosen from the data shape and the question

`recommend_chart` takes `data_kind` and `purpose` and returns a chart plus the
rejected alternatives **with reasons**. It refuses outright:

* a pie chart for comparison or composition with more than 4 categories — angle is
  a poor encoding and the categories become unreadable;
* dual axes — two scales on one frame invite a false crossing point;
* a bar chart for a continuous distribution — bars imply discrete bins and a zero
  baseline that a continuous density does not have.

### R7.2 A bar chart's baseline is always zero

A bar whose axis starts above zero exaggerates the ratio between bars. If a
requested `ylim` excludes zero, the call raises rather than drawing a misleading
figure.

### R7.3 Units go in the axis label

`Concentration (mg/L)`, not `mg/L` floating alone. The label is what a figure
caption is read against.

### R7.4 The error-bar definition is in the footnote

`Error bars: 95% CI of the mean (t, df=n-1)` or `±1 SD` or `±1 SE`. A reader must
not have to guess, because SD and SE differ by √n and support opposite readings.

### R7.5 Every panel prints its n

`n=` per group, inside the plot area. A comparison without its sample sizes cannot
be judged.

### R7.6 Colour survives greyscale and colour-vision deficiency

The palette is Okabe-Ito. `grayscale_ok` computes the WCAG relative luminance of
each pair and fails any pair below the separation threshold, so a figure printed in
grey still separates its series.

---

## Part 8 — Reporting

### R8.1 No number is typed by hand

Every number in `report.md` and `quality_report.md` is read from the same object
`result.json` carries. There is no literal in the rendering code.

### R8.2 The check runs backwards

After rendering, `verify_numbers` re-parses the markdown and looks each number up
in the result table's numeric ledger. A number that does not resolve is a
consistency defect, written to `uncertainty` and recorded in
`evidence.report_consistency_check`.

**Why backwards**: a forward check ("did I print every value?") misses values that
were printed but computed elsewhere. The backwards check is the only one that
catches a hand-written number.

### R8.3 A quantity is the same quantity in any spelling

`0.0555` in the table and `5.6%` in prose are the same measurement; the ledger
registers both spellings. Denominators, counts and p values likewise. Statistical
notation (confidence levels, common α values, the Cohen reference year) is
whitelisted explicitly and the whitelist is reported in the check result, rather
than silently skipping those tokens.

### R8.4 What is not produced is said so

A contract field the case does not supply the inputs for is emitted as
`{"status": "not_produced", "reason": "..."}`. `coverage.all_present` is computed
over the emitted result and `genuinely_produced` excludes those placeholders, so
"present" and "actually produced" are never conflated.

---

## Part 9 — Contract

### R9.1 The contract is read from the case

`output_contract` is looked up in the case object under
`output_contract` / `outputContract` / `output-contract` / `delivery_contract` /
`result_contract`, and its field list under
`required_fields` / `requiredFields` / `required` / `fields` / `outputs`. Nested
locations (`input`, `inputs`, `case`, `payload`, `request`, `meta`, `task`) are
searched to depth 3.

### R9.2 A missing contract is admitted, not imitated

If no contract is readable, the Skill falls back to its documented default field
set and sets `contract_coverage.source = "skill_default"`. A reviewer can then see
at a glance that the fields were the Skill's choice, not the platform's
requirement.

### R9.3 `all_present` is computed

It is `bool(fields) and not missing`, evaluated over the emitted result. No script
in this package writes it as a literal `true`; `tests/inject_contract.py` proves
this by injecting a field name the Skill has never seen and asserting it appears.

---

## Part 10 — Failure behaviour

### R10.1 Partial is a success state

Exit `1` means the result is written, the limits are named in `uncertainty`, and
the contract was resolved. The platform should treat it as `partial` and read the
caveats, not as a crash.

### R10.2 No table means no invented table

If no readable table is found, `result.json` documents the attempt
(`main_result.attempts`) and says the cleaning could not run. It does not produce
an empty analysis that looks like a clean one.

### R10.3 A failed step is named

A test that raises is recorded as `status: "failed"` with the exception text, and
an uncertainty entry is added. It is never reported as a non-significant result.

### R10.4 Every run is reproducible

Bootstrap seeds are fixed at 0. Two runs over the same case produce byte-identical
`result.json` after timestamp and path scrubbing; `tests/test_pipeline.py` asserts
this.