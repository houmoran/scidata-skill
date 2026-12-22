# Cleaning workorder — mixed-unit nitrate survey

The table `measurements.csv` and the dictionary `data_dictionary.csv` describe
nitrate concentrations measured at several sites. The instrument exported the
concentration in **whatever unit the operator had selected**: `mg/L`, `μg/mL`,
`ng/mL`, `μg/L` and `g/L` all appear in the same column.

## What is required

1. Convert every concentration to the **canonical unit declared in the dictionary**
   (`mg/L`), using each row's own unit — not one unit for the whole column.
2. Record the factor and its inverse for every unit spelling, so any converted value
   can be taken back to the number the source reported.
3. Check the converted values against the dictionary's physical range; a value that
   was impossible in its own unit must be identified after conversion.
4. Separate the missing kinds as usual: a `-999` sentinel, a `<0.001` below-detection
   result and a blank cell are different things and must not be treated alike.
5. Do not impute a missing concentration and do not infer population statistics from
   this survey; this is an aggregate table, not raw replicates.
6. Produce a field-level quality report whose numbers match the cleaned table.

## Why the unit step matters

`W-16` reports `0.018 g/L`. A cleaner that ignores the unit column reads it as
0.018 mg/L — a difference of a factor of 1000 — and every summary that follows is
wrong without anything looking broken.
