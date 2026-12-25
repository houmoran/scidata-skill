# -*- coding: utf-8 -*-
"""Fetch the UCI Wine table as UTF-8 TSV (real third-party data for a real run).

Source: UCI Machine Learning Repository, data set 109 "Wine"
(https://archive.ics.uci.edu/dataset/109/wine), a public, citable chemical
analysis table.  It is used only so that ``tests/fixtures/case_real`` can be a
run on data this package did not invent; nothing here asserts a scientific
conclusion.

``wine.tsv`` is generated on demand and is therefore NOT shipped (it would add
weight to the package and is not needed to review the Skill).  Run this module
once if you want to reproduce the recorded run.
"""

import io
import os
import urllib.request
import zipfile

URL = "https://archive.ics.uci.edu/static/public/109/wine.zip"

COLUMNS = [
    "cultivar", "alcohol", "malic_acid", "ash", "ash_alkalinity", "magnesium",
    "total_phenols", "flavanoids", "nonflavonoid_phenols", "proanthocyanins",
    "color_intensity", "hue", "od280_od315", "proline",
]


def fetch(dest, url=URL, timeout=60):
    """Download the UCI zip and write ``dest`` as a header + tab-separated rows."""
    raw = urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
        timeout=timeout).read()
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".data")
                    or n.endswith(".csv"))
        text = zf.read(name).decode("utf-8", "replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    with open(dest, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\t".join(COLUMNS) + "\n")
        for ln in lines:
            cells = [c for c in ln.replace(";", ",").split(",") if c != ""]
            if len(cells) < len(COLUMNS):
                continue
            fh.write("\t".join(cells[:len(COLUMNS)]) + "\n")
    return dest


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    print(fetch(os.path.join(here, "wine.tsv")))
