# Internal interface contract (authoritative for module authors)

Package root: `D:\玻尔\pkg\scidata`
Python 3.9+. **Pure standard library only** in `scripts/scid/stats_core.py` and
`scripts/scid/svgplot.py` — no numpy/pandas/scipy/matplotlib imports at module level
or inside functions. Every number must be computed, never tabulated by hand.

All modules must:
- be importable as `from scid import stats_core` with `scripts/` on `sys.path`;
- define `__all__`;
- contain no top-level side effects (no prints, no file writes, no reading argv);
- use `# -*- coding: utf-8 -*-` and be UTF-8 without BOM;
- raise `ValueError` with a clear message on invalid input rather than returning None;
- degrade explicitly: every result dict carries `"status": "ok"` or
  `"status": "not_applicable"` / `"insufficient_data"` with `"note"` explaining why.

Floats may be returned as plain `float`; `None` is allowed only where documented.

---

## 1. `scid/stats_core.py`

### 1.1 Distributions

```python
def norm_cdf(z: float) -> float          # P(Z <= z)
def norm_sf(z: float) -> float           # P(Z >  z)
def norm_ppf(p: float) -> float          # inverse CDF, 0<p<1
def t_cdf(t: float, df: float) -> float
def t_sf(t: float, df: float) -> float
def t_ppf(p: float, df: float) -> float
def chi2_sf(x: float, df: float) -> float
def f_sf(x: float, df1: float, df2: float) -> float
def t_ppf_two_sided(alpha: float, df: float) -> float   # t_{1-alpha/2}
```

Accuracy target: `abs(err) <= 1e-9` relative against published tables for
`t_ppf(0.975, 10) = 2.2281388519862744`, `norm_ppf(0.975) = 1.959963984540054`,
`chi2_sf(3.841458820694124, 1) ~= 0.05`, `f_sf(4.9646, 2, 27) ~= 0.05`.
Implement special functions yourself (Lanczos log-gamma, regularized incomplete
beta `betainc`, regularized incomplete gamma `gammainc`) with continued fractions
and Lentz's algorithm. Do not call `math.erf` only — it is fine to *use* `math.erf`
for the normal CDF (it is stdlib), but Student-t / chi2 / F need your own betainc
and gammainc.

### 1.2 Descriptives

```python
def quantile(sorted_values: list, p: float) -> float    # Hyndman-Fan type 7
def describe(values: list, *, unit: str | None = None) -> dict
```

`describe` keys (all always present):

| key | meaning |
|-|-|
| `n` | count of non-missing finite values |
| `n_missing` | count of `None`/NaN entries in the input list |
| `mean`,`sd`,`se` | sd is sample sd (n-1); se = sd/sqrt(n); `None` if n<2 |
| `median`,`q1`,`q3`,`iqr` | type-7 quantiles |
| `min`,`max`,`range` | |
| `cv` | sd/mean if mean != 0 else `None` |
| `skewness`,`kurtosis_excess` | bias-corrected (G1, G2) if n>=3/4 else `None` |
| `ci95_mean` | `[lo, hi]` using t with df=n-1; `None` if n<2 |
| `ci95_median` | distribution-free order-statistic interval; `None` if n<6 |
| `unit` | echo of `unit` |
| `status` | `ok` / `insufficient_data` (n<2) / `not_applicable` (n==0) |
| `note` | human-readable caveat string |

### 1.3 Normality

```python
def shapiro_wilk(values: list) -> dict      # Royston AS R94
def dagostino_pearson(values: list) -> dict # K^2 omnibus
def normality_screen(values: list, *, alpha: float = 0.05) -> dict
```

`shapiro_wilk` keys: `test` (`"Shapiro-Wilk"`), `W`, `p`, `n`, `status`, `note`.
Valid for `3 <= n <= 5000`. Must reproduce known values to ~1e-4:
`shapiro_wilk([2.1,2.4,2.6,2.8,3.0,3.2,3.5,3.7,3.9,4.2])` ≈ W=0.9689, p≈0.880
(tolerance 0.01 on p is acceptable, W within 1e-3).

`normality_screen` picks Shapiro-Wilk for 3<=n<=5000, else D'Agostino-Pearson,
else returns `status="insufficient_data"`. Returns `test`, `statistic`, `p`,
`normal` (bool: p >= alpha), `alpha`, `n`, `status`, `note` where note states the
decision rule and the small-sample caveat.

### 1.4 Variance homogeneity

```python
def levene_bf(groups: list[list]) -> dict   # Brown-Forsythe (median-centred)
def bartlett(groups: list[list]) -> dict
```
Keys: `test`, `statistic`, `df1`, `df2`, `p`, `equal_variance` (bool at 0.05),
`status`, `note`.

### 1.5 Tests

Every test returns a dict with `test` (the human name), `statistic`, `df` (number
or `[df1,df2]` or `None`), `p`, `n` (dict of group sizes), `status`, `note`,
and `assumptions` (dict of the assumption checks actually run, may be `{}`).

```python
def t_test_independent(a, b, *, equal_var=False) -> dict
def t_test_paired(a, b) -> dict
def mann_whitney(a, b) -> dict           # normal approx + tie + continuity correction, exact for n<=8 via enumeration
def wilcoxon_signed_rank(a, b) -> dict   # normal approx with tie correction
def one_way_anova(groups) -> dict
def kruskal_wallis(groups) -> dict
def chi_square_ independence(table: list[list]) -> dict   # -> name it chi_square_test
def fisher_exact_2x2(table: list[list]) -> dict
```

`mann_whitney` must expose `u_statistic`, `p`, plus `rank_biserial_r`.

### 1.6 Correlation

```python
def pearson(x, y) -> dict     # r, p (t approximation), n, ci95 (Fisher z), status, note
def spearman(x, y) -> dict    # rho, p, n, status, note  (tie-corrected ranks)
```

### 1.7 Effect sizes

```python
def cohens_d(a, b) -> float            # pooled sd, b - a direction (positive => b larger)
def hedges_g(a, b) -> float            # small-sample correction
def glass_delta(a, b) -> float
def d_ci(a, b, *, alpha=0.05, method="noncentral_t") -> list  # [lo, hi]
def eta_squared(groups) -> float
def omega_squared(groups) -> float
def rank_biserial(a, b) -> float
def cramers_v(table) -> float
def effect_size_block(a, b, *, design="independent") -> dict
```
`effect_size_block` returns `{"measure","value","ci95","interpretation","note"}`
where `interpretation` uses explicit Cohen thresholds and names them
(`"small (0.2<=|d|<0.5 per Cohen 1988)"`).

### 1.8 Multiplicity

```python
def holm(pvalues: list) -> dict      # {"method","adjusted","reject","alpha"}
def benjamini_hochberg(pvalues) -> dict
def bonferroni(pvalues) -> dict
```

### 1.9 Resampling

```python
def bootstrap_ci(values, *, stat="mean", n_resamples=2000, alpha=0.05, seed=0) -> dict
```
`seed`-deterministic (use `random.Random(seed)`). Keys: `statistic`, `estimate`,
`ci95`, `n_resamples`, `seed`, `method`, `status`.

### 1.10 Self-consistency helper

```python
def power_two_sample(d, n1, n2, alpha=0.05) -> float   # post-hoc power, clearly labelled
```

---

## 2. `scid/svgplot.py`

Pure-stdlib SVG figure engine. Output must be a **complete, standalone, valid SVG
document** (xmlns, width/height in `pt`, `viewBox`) that renders correctly in a
browser and in LibreOffice/Inkscape. Text must be UTF-8 with
`font-family="DejaVu Sans, Arial, sans-serif"` and must not rely on an external CSS.

```python
PALETTE: dict          # name -> hex, colour-blind safe (Okabe-Ito based)
GRAYSCALE_ORDER: list  # hex strings, monotonically decreasing luminance,
                       # pairwise luminance gap >= 12% so shapes stay distinguishable
                       # in greyscale print
def luminance(hex_color: str) -> float           # WCAG relative luminance
def contrast_ratio(c1: str, c2: str) -> float    # WCAG ratio
def grayscale_ok(colors: list[str]) -> dict     # {"ok":bool,"min_contrast":float,
                                                #  "pairs":[{"pair":[i,j],"ratio":..}],
                                                #  "note":str}
def wcag_ok(colors: list[str], *, background="#ffffff") -> dict
def axis_ticks(vmin: float, vmax: float, *, target=5) -> list[float]  # "nice" 1/2/5*10^k
def fmt_num(x: float, *, sig=3) -> str

class Figure:
    def __init__(self, width_pt=340, height_pt=240, *, title="", subtitle=""): ...
    # low-level drawing primitives, all appending to self._els
    def panel(self, x, y, w, h, *, xlabel="", ylabel="", xlim=None, ylim=None,
              xticks=None, yticks=None, grid=True): -> Panel
    def text(self, x, y, s, *, size=8, anchor="start", weight="normal",
             rotate=None, color="#222222"): ...
    def legend(self, entries: list[dict], *, x=..., y=...): ...  # entries: label,color,shape
    def footnote(self, s: str): ...
    def to_svg(self) -> str
    def save(self, path: str) -> str      # writes UTF-8, returns path

class Panel:
    def map_xy(self, x: float, y: float) -> tuple[float, float]
    def line(self, pts: list[tuple], *, color="#333", width=1.0, dash=None): ...
    def points(self, pts: list[tuple], *, color, shape="circle", size=3.0,
               opacity=1.0, label=None): ...
    def bars(self, cats: list[str], heights: list[float], *, colors=None,
             err=None, err_label="", width_frac=0.7): ...
    def box(self, x: float, stats: dict, *, width=0.5, color="#333",
            fill="#ffffff", show_outliers=True, outliers=None): ...
    def hline(self, y, *, color="#999", dash="4 3", label=None): ...
    def vline(self, x, ...): ...
    def band(self, x0, x1, y0, y1, *, color="#eeeeee", opacity=0.5): ...
```

High-level charts, each returning a dict
`{"svg": str, "path"?: str, "chart": "boxplot", "why": "...", "note": "..."}`:

```python
def boxplot(groups: list[dict], *, title="", ylabel="", unit="", footnote="",
            width_pt=340, height_pt=240) -> dict
    # groups: [{"label":str,"values":list[float],"color":str}]
    # draws the 5-number summary + outliers, n under each box
def bar_with_error(groups: list[dict], *, error="95ci"|"sd"|"se", ...) -> dict
def scatter(xs, ys, *, groups=None, xlabel, ylabel, show_fit=False, ...) -> dict
def line_series(series: list[dict], *, xlabel, ylabel, ...) -> dict
def histogram(values, *, bins=None, xlabel, ylabel="count", ...) -> dict
def ecdf(values, *,...) -> dict
def qq_plot(values, *, ...) -> dict      # normal Q-Q with reference line
def forest(estimates: list[dict], *, ...) -> dict   # estimate + ci95 per row, null line at 0
def heatmap(matrix, row_labels, col_labels, *, ...) -> dict
```

Every chart function must:
- put the unit in the axis label (`"Concentration (mg/L)"`, not `"mg/L"` alone);
- state n per group inside the plot area;
- when `error` is used, write the definition in the footnote
  (`"Error bars: 95% CI of the mean (t, df=n-1)."`);
- never truncate a bar-chart baseline (bars start at 0);
- refuse to draw a pie chart (raise `ValueError` with the reason);
- return a `why` string naming the data shape and analysis purpose that justify the
  chart type, and a `note` listing alternatives considered and rejected with reasons.

### 2.1 Chart selection

```python
def recommend_chart(*, n_series:int, data_kind:str, purpose:str, n_categories:int=0,
                    paired:bool=False) -> dict
```
`data_kind` in `{"continuous","categorical","time","multivariate","count"}`;
`purpose` in `{"distribution","comparison","relationship","trend","composition"}`.
Returns `{"chart","alternatives":[{"chart","why_not"}],"reason","status","note"}`.
Must reject pie for comparison/composition with >4 categories, reject dual axes,
reject bar charts for distributions of continuous data.

---

## 3. Integration notes

- `scid/svgplot.py` must import **nothing** from the other `scid` modules.
- `scid/stats_core.py` may import `math`, `statistics`, `random`, `itertools`,
  `functools`, `bisect` only.
- Both modules must pass `python -m py_compile` and the self-tests in
  `tests/test_stats_core.py` / `tests/test_svgplot.py` (written by the module
  author alongside the module, self-contained, runnable with
  `python tests/test_stats_core.py` printing `PASS n/n` and exiting 0).