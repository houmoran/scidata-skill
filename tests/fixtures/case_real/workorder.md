# Workorder — one publication figure from the UCI Wine table

The table `wine.tsv` is the UCI Wine data set: 178 wines from three cultivars,
each with 13 chemical measurements. The dictionary `data_dictionary.csv` gives
each field's meaning, unit and valid range.

## The question

Which single chemical measurement separates the three cultivars best, and how
should that be shown in one figure that a journal could print without rework?

## What is required

1. Read the dictionary first; use its units and valid ranges. Report any value
   outside a valid range rather than silently keeping it.
2. Choose the figure from the data shape and the question, and say which chart
   types you rejected and why.
3. The figure must carry: axis labels **with units**, a legend or an explicit
   per-group label, the sample size per group, and a footnote that states what
   the error bars are (SD, SE or CI) — or states that there are none.
4. Every visual element must correspond to a number in the result table. State
   the mapping (which file, which column) so a reader can check it.
5. Report the assumption checks behind any test you quote, an effect size with
   its interval, and the multiplicity-corrected p for every comparison you make.
6. Say what you could not do. A missing figure with a stated reason is better
   than a pretty figure whose numbers cannot be traced.
