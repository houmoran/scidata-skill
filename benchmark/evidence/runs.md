# Real-data run (not an authored fixture)

Data: **UCI Wine**, https://archive.ics.uci.edu/dataset/109/wine — 178 wines, 13 chemical measurements, 3 cultivars. Fetched by `tests/fixtures/case_real/loader.py` (public URL, reproducible).

| item | value |
|-|-|
| exit code | 0 |
| status | ok |
| contract fields all present | True |
| rows in | 178 |
| rows out | 178 |
| grouping field | cultivar |
| comparisons | 13 |
| multiplicity | holm over 13 |
| figures | 27 |
| wall clock s | 1.10 |

## Top comparisons (effect size, corrected p)

| field | test | effect size | p | p adjusted |
|-|-|-|-|-|
| flavanoids | Kruskal-Wallis | epsilon-squared = 0.737 | 4.71e-29 | 5.65e-28 |
| proline | Kruskal-Wallis | epsilon-squared = 0.673 | 1.4e-26 | 1.54e-25 |
| color_intensity | Kruskal-Wallis | epsilon-squared = 0.650 | 1.04e-25 | 1.04e-24 |
| alcohol | one-way ANOVA | eta-squared = 0.607 | 3.32e-36 | 4.32e-35 |
| od280_od315 | Kruskal-Wallis | epsilon-squared = 0.605 | 5.69e-24 | 5.12e-23 |
| total_phenols | Kruskal-Wallis | epsilon-squared = 0.528 | 5.03e-21 | 4.02e-20 |
| hue | Kruskal-Wallis | epsilon-squared = 0.522 | 8.46e-21 | 5.92e-20 |
| proanthocyanins | Kruskal-Wallis | epsilon-squared = 0.336 | 1.22e-13 | 6.09e-13 |
| ash_alkalinity | one-way ANOVA | eta-squared = 0.290 | 9.44e-14 | 5.67e-13 |
| malic_acid | Kruskal-Wallis | epsilon-squared = 0.283 | 1.36e-11 | 5.43e-11 |
| magnesium | Kruskal-Wallis | epsilon-squared = 0.229 | 1.55e-09 | 4.64e-09 |
| nonflavonoid_phenols | Kruskal-Wallis | epsilon-squared = 0.225 | 2.22e-09 | 4.64e-09 |

## Primary figure

- `boxplot_alcohol.svg` — boxplot (selected first among 27 figures)

## Report consistency checks

- report_consistency_check: ok=True, numbers checked=940, unresolved=0
- quality_report_consistency_check: ok=True, numbers checked=81, unresolved=0

## Uncertainty recorded (3)

- dictionary data_dictionary.csv contributed 14 field entries
- field 'proline' declares unit 'mg/L' which is not in the conversion table; values are reported in the source unit
- the case named 'cultivar' as the key, but that column is a group label (3 distinct values across 178 rows); it was rejected as a key so the table keeps one row per record

---

Deterministic stress runs (seeded), recorded from an actual run.

| case | exit | status | rows in | rows out | seconds | contract ok |
|-|-|-|-|-|-|-|
| 20000 rows | 0 | ok | 20000 | 20000 | 11.41 | True |
| 300 rows x 200 columns | 0 | ok | 300 | 300 | 4.87 | True |
| all values out of range | 1 | partial | 20 | 0 | 0.61 | True |

## Stated limits

- Per-run budget: the platform allows 900 s; the runs above finish well inside it. The Skill does no network access and no model calls.
- Memory: the whole table is held in memory once as parsed rows plus one profile per column; a million rows at 20 columns is the practical ceiling on a 2 GB container. Beyond that, pre-aggregate.
- Output: one result.json, one CSV per table, one SVG per figure; figures grow linearly with the number of compared fields.


## Four-condition comparison (same checker)

| naive | middle | strong | skill | possible |
|-|-|-|-|-|
| 0 | 4 | 3 | 26 | 26 |
