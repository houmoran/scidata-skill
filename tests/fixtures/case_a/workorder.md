# Cleaning workorder — campaign 2024-Q1 nitrate

You are given the field export `samples.csv`, the data dictionary
`data_dictionary.csv`, and this workorder.

## What is required

1. Reconcile the duplicate sample entries. The key is `sample_code` together with
   `collection_date`; the field sheet and the logger disagree on case and on
   trailing whitespace, which is not a different sample.
2. Separate the missing-value kinds. A blank cell, a `-999` written by the logger,
   and a `<0.05` below-detection result are three different things and must not be
   collapsed into one treatment. Do not write 0 for a below-detection result.
3. Check `concentration` against the physical bounds in the dictionary and look for
   distribution outliers. State, per record, whether it was kept, flagged or
   dropped, and why.
4. Convert every value to the canonical unit declared in the dictionary, keeping a
   mapping so the conversion can be undone.
5. Produce a field-level quality report whose counts match the cleaned table.

## What is being compared

The comparison between sites is the question this cleaning supports; report it with
an effect size and a confidence interval, and correct for the number of comparisons
you make.