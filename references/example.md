-- Example input and example output, marked as an example.

-- The two files below are illustrative. They are NOT an organiser fixture and
-- NOT a formal case result. The numbers are produced by the code in this package
-- and are shown only so the interface is unambiguous.

============================================================
EXAMPLE INPUT
============================================================

input/case.json
{
 "case_id": "example-001",
 "output_contract": {"required_fields": ["case_id", "status", "main_result", "provenance"]},
 "input_dir": "input",
 "key_fields": ["sample_code", "collection_date"]
}

input/measurements.csv
sample_code,collection_date,analyte,concentration,unit
S-01,2024-03-01,NO3,12.4,mg/L
s-01 ,2024-03-01,NO3,12.4,mg/L          <- near-duplicate key, collapses into S-01
S-02,2024-03-02,NO3,-999,mg/L           <- logger sentinel, classified entry_missing
S-03,2024-03-03,NO3,<0.05,mg/L          <- below detection, classified below_lod
S-04,2024-03-04,NO3,15.1,mg/L
S-05,2024-03-05,NO3,18.9,mg/L
S-06,2024-03-06,NO3,14.2,mg/L

input/data_dictionary.csv
field,description,unit,valid_min,valid_max,role
sample_code,Sample identifier,,,,"key"
collection_date,Collection date (ISO 8601),,,,"key"
concentration,Nitrate concentration in the filtered sample,mg/L,0.05,50,"measure"
unit,Unit the concentration is recorded in,,,,

============================================================
EXAMPLE INVOCATION
============================================================

python scripts/run.py --case input/case.json --out out/

or, pointing at the directory instead of the file:

python scripts/run.py --case input --out out/

============================================================
EXAMPLE OUTPUT (illustrative, not a formal result)
============================================================

exit code: 0

out/result.json (abridged)
{
 "case_id": "example-001",
 "status": "ok",
 "contract_coverage": {
   "fields": ["case_id", "status", "main_result", "provenance"],
   "present": ["case_id", "status", "main_result", "provenance"],
   "missing": [],
   "all_present": true,
   "genuinely_produced": ["case_id", "status", "main_result", "provenance"],
   "source": "platform"
 },
 "change_log": [
   {"seq": 1, "kind": "missing_value", "field": "concentration",
    "n_affected": 2, "affected_rows": [2, 3],
    "before": {"2": "-999", "3": "<0.05"},
    "after": "left censored / sentinel removed",
    "rule": "R2.3 below-LOD is left-censored, never zeroed",
    "rationale": "a '<LOD' result is a real observation in [0, LOD) ...",
    "reversible": true},
   {"seq": 2, "kind": "duplicate", "field": "sample_code,collection_date",
    "n_affected": 1, "affected_rows": [1],
    "rule": "R4.3 most complete record survives",
    "rationale": "most complete record (5 non-empty fields)", "reversible": true}
 ],
 "fault_diagnosis": [
   {"field": "concentration", "kind": "entry_missing", "n": 1, "rows": [2]},
   {"field": "concentration", "kind": "below_lod",   "n": 1, "rows": [3]},
   {"field": "sample_code,collection_date", "kind": "duplicate", "n": 1, "rows": [1]}
 ],
 "main_result": {
   "table": {"rows_in": 6, "rows_out": 5, "key_fields": ["sample_code", "collection_date"]}
 },
 "provenance": {"contract_source": "platform", "deterministic": true, "seeds": {"bootstrap": 0}}
}

out/report.md (abridged)
# Analysis report
## 2. Descriptives
| field         | unit | n | mean | sd   | median |
|---------------|------|---|------|------|--------|
| concentration | mg/L | 3 | 15.1 | 2.35 | 15.1   |
...
## 7. Limitations and uncertainty
- field 'concentration' is 33% missing; its statistics describe only the observed
  values and do not estimate the population

------------------------------------------------------------
Note on the example's numbers
------------------------------------------------------------
n=3 because the sentinel and the censored value are excluded from the descriptive
statistics by R2.2 and R2.3, and the duplicate is collapsed by R4.3. A naive
cleaner that dropped blank rows would report n=6 with a mean of 6.5 -- the closed
form of the bias R2.2 exists to prevent.