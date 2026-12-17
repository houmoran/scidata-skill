# -*- coding: utf-8 -*-
"""scid — reproducible scientific data analysis Skill engine.

Modules
-------
contract   Platform output-contract resolution and honest coverage accounting.
io         Robust table loading (csv/tsv/xlsx/json/sqlite) with provenance.
clean      Field-level cleaning rules: missing, outliers, duplicates, units.
stats_core Pure-standard-library statistical inference.
svgplot    Pure-standard-library publication-grade SVG figures.
analyze    Multi-step analysis orchestration.
report     Report generation whose numbers are read back from the result table.
run        Command-line entry point; writes result.json.
"""

__all__ = [
    "contract",
    "io",
    "clean",
    "stats_core",
    "svgplot",
    "analyze",
    "report",
    "run",
]

__version__ = "1.0.0"