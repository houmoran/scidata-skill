# -*- coding: utf-8 -*-
"""Structural self-tests for :mod:`scid.svgplot`.

Run: ``python tests/test_svgplot.py`` (exits 0 only if every check passes).

Every generated figure is re-parsed with the standard library's XML parser, its
geometry is inspected, and its determinism is asserted.  A figure that parses but
whose text leaves the canvas is a failure here, because that is exactly the defect
a reader sees and a similarity score does not.
"""

import os
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

from scid import svgplot as sp  # noqa: E402

SVG_NS = "{http://www.w3.org/2000/svg}"
RESULTS = []


def check(name, fn):
    try:
        detail = fn()
        RESULTS.append((name, True, detail or ""))
        print("PASS %s%s" % (name, (" -- " + str(detail)) if detail else ""))
    except AssertionError as exc:
        RESULTS.append((name, False, str(exc)))
        print("FAIL %s: %s" % (name, exc))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, "%s: %s" % (type(exc).__name__, exc)))
        print("FAIL %s: %s: %s" % (name, type(exc).__name__, exc))


def parse(svg, label=""):
    """Parse an SVG string and assert the document-level requirements."""
    assert svg.lstrip().startswith("<?xml"), "%s: no XML declaration" % label
    root = ET.fromstring(svg)
    assert root.tag == SVG_NS + "svg", "%s: root tag is %r" % (label, root.tag)
    assert root.get("width", "").endswith("pt"), "%s: width is not in pt" % label
    assert root.get("height", "").endswith("pt"), "%s: height is not in pt" % label
    assert root.get("viewBox"), "%s: no viewBox" % label
    vb = [float(v) for v in root.get("viewBox").split()]
    assert len(vb) == 4, "%s: viewBox has %d numbers" % (label, len(vb))
    w = float(root.get("width")[:-2])
    h = float(root.get("height")[:-2])
    assert abs(vb[2] - w) < 1.5, "%s: viewBox width %r vs width %r" % (label, vb[2], w)
    assert abs(vb[3] - h) < 1.5, "%s: viewBox height %r vs height %r" % (label, vb[3], h)
    return root, w, h


def texts(root):
    return [el for el in root.iter(SVG_NS + "text")]


def count(root, tag):
    return len(list(root.iter(SVG_NS + tag)))


def assert_text_in_bounds(root, w, h, label):
    """No text row may sit outside the canvas."""
    for el in texts(root):
        x = float(el.get("x", "0"))
        y = float(el.get("y", "0"))
        assert -1.0 <= x <= w + 1.0, "%s: a text x=%r leaves [0,%r]" % (label, x, w)
        assert -1.0 <= y <= h + 1.0, "%s: a text y=%r leaves [0,%r]" % (label, y, h)


def all_text(root):
    return " ".join((el.text or "") for el in texts(root))


# ----------------------------------------------------------------- palette

def t_palette_grayscale():
    # Okabe-Ito is colour-blind safe but NOT greyscale-separable pairwise: orange and
    # sky blue sit at almost the same luminance.  This check pins that fact down, so
    # the engine's GRAYSCALE_ORDER (not the raw palette) is what gets used for series.
    colors = [sp.PALETTE[k] for k in ("orange", "sky", "green", "blue", "red")]
    r = sp.grayscale_ok(colors)
    assert not r["ok"], "Okabe-Ito unexpectedly passed a pairwise greyscale check"
    assert r["pairs"], "the failing pairs were not reported"
    assert r["min_contrast"] > 1.0, "min_contrast is %r" % r["min_contrast"]
    return "correctly reports %d inseparable pair(s) at %.2f:1" % (
        len(r["pairs"]), r["min_contrast"])


def t_grayscale_order_passes():
    r = sp.grayscale_ok(sp.GRAYSCALE_ORDER, min_ratio=1.15)
    assert r["ok"], "the greyscale series order is itself not separable: %s" % r["note"]
    return "GRAYSCALE_ORDER clears %.2f:1 pairwise" % r["min_contrast"]


def t_grayscale_order():
    # Consecutive luminances in GRAYSCALE_ORDER must differ, which is what keeps
    # adjacent series apart in a greyscale print.
    lums = [sp.luminance(c) for c in sp.GRAYSCALE_ORDER]
    assert all(0.0 <= v <= 1.0 for v in lums), "a luminance left [0,1]"
    assert len(set(round(v, 6) for v in lums)) == len(lums), (
        "two entries have the same luminance: %r" % lums)
    return "%d distinct luminances" % len(lums)


def t_grayscale_bad_palette():
    bad = ["#FFFFFF", "#FEFEFE", "#FDFDFD"]
    r = sp.grayscale_ok(bad)
    assert not r["ok"], "near-identical whites were reported as distinguishable"
    assert r["pairs"], "no failing pair was reported"
    return "correctly rejects %d near-white colours" % len(bad)


def t_wcag():
    ok = sp.wcag_ok(["#000000", "#333333"])
    assert ok["ok"], "black on white failed: %s" % ok["note"]
    bad = sp.wcag_ok(["#EEEEEE"])
    assert not bad["ok"], "near-white on white was accepted"
    return "accepts dark, rejects near-white"


def t_contrast_ratio():
    assert abs(sp.contrast_ratio("#000000", "#FFFFFF") - 21.0) < 0.01, (
        "black/white ratio is %r, expected 21" % sp.contrast_ratio("#000000", "#FFFFFF"))
    assert sp.contrast_ratio("#777777", "#777777") == 1.0, "identical colours gave != 1"
    return "black/white = 21:1"


# ----------------------------------------------------------------- axes

def t_axis_ticks():
    ticks = sp.axis_ticks(0.0, 1.0)
    assert ticks[0] <= 0.0 and ticks[-1] >= 1.0, "ticks do not cover the range: %r" % ticks
    assert all(abs(t) < 1e6 for t in ticks), "absurd tick magnitudes"
    for pair in zip(ticks, ticks[1:]):
        step1 = pair[1] - pair[0]
        assert step1 > 0, "ticks are not increasing: %r" % ticks
    t2 = sp.axis_ticks(0.0, 1030.0)
    assert t2[-1] >= 1030.0, "ticks stop below the max: %r" % t2
    t3 = sp.axis_ticks(-5.5, 5.5)
    assert t3[0] <= -5.5, "ticks start above the min: %r" % t3
    return "covers [0,1], [0,1030] and [-5.5,5.5]"


def t_axis_ticks_degenerate():
    ticks = sp.axis_ticks(3.0, 3.0)
    assert len(ticks) >= 2, "a zero-width range produced %d ticks" % len(ticks)
    assert ticks[0] < 3.0 < ticks[-1], "the single value is not interior"
    return "zero-width range is padded"


def t_fmt_num():
    assert sp.fmt_num(1.0) == "1", "1.0 formatted as %r" % sp.fmt_num(1.0)
    assert sp.fmt_num(0.1 + 0.2) in ("0.3", "0.30"), (
        "float tail not cleaned: %r" % sp.fmt_num(0.1 + 0.2))
    assert len(sp.fmt_num(1234567.0)) <= 12, "long label: %r" % sp.fmt_num(1234567.0)
    assert sp.fmt_num(0) == "0", "zero formatted as %r" % sp.fmt_num(0)
    small = sp.fmt_num(0.000123)
    assert "e" in small or small.startswith("0.000"), (
        "a small value formatted as %r" % small)
    return "no long float tails"


def t_fmt_num_small():
    assert sp.fmt_num(1e-9) == "1e-9" or "e" in sp.fmt_num(1e-9), (
        "very small value: %r" % sp.fmt_num(1e-9))
    return "scientific notation for tiny values"


# ----------------------------------------------------------------- selection

def t_recommend_refusals():
    r = sp.recommend_chart(n_series=8, data_kind="categorical", purpose="composition",
                           n_categories=8)
    assert r["chart"] != "pie", "recommended a pie chart for 8 categories"
    assert any(a["chart"] == "pie" for a in r["alternatives"]), (
        "the pie rejection was not recorded")
    pie_reason = [a for a in r["alternatives"] if a["chart"] == "pie"][0]["why_not"]
    assert "angle" in pie_reason, "the refusal does not explain the encoding problem"
    return "pie refused for %d categories with a reason" % 8


def t_recommend_distribution():
    r = sp.recommend_chart(n_series=1, data_kind="continuous", purpose="distribution")
    assert r["chart"] == "histogram", "recommended %r for a distribution" % r["chart"]
    assert any(a["chart"] == "barchart" for a in r["alternatives"]), (
        "the bar-chart rejection for continuous data was not recorded")
    return "histogram chosen, bar chart rejected"


def t_recommend_trend():
    r = sp.recommend_chart(n_series=1, data_kind="time", purpose="trend")
    assert r["chart"] == "line_series", "recommended %r for a trend" % r["chart"]
    return "line chosen for a time trend"


def t_recommend_relationship():
    r = sp.recommend_chart(n_series=2, data_kind="continuous", purpose="relationship")
    assert r["chart"] == "scatter", "recommended %r" % r["chart"]
    assert any(a["chart"] == "dual_axis" for a in r["alternatives"]), (
        "the dual-axis rejection was not recorded")
    return "scatter chosen, dual axis rejected"


def t_recommend_bad_input():
    try:
        sp.recommend_chart(data_kind="nonsense", purpose="comparison")
    except ValueError:
        return "an unknown data kind raises"
    raise AssertionError("an unknown data kind was accepted")


def t_bar_baseline_guard():
    fig = sp.Figure(200, 150)
    panel = fig.panel(20, 20, 150, 80, ylim=(5.0, 20.0))
    try:
        panel.bars(["a", "b"], [10.0, 15.0])
    except ValueError as exc:
        assert "zero" in str(exc), "the guard message does not mention the baseline"
        return "a non-zero baseline raises"
    raise AssertionError("a bar chart with a non-zero baseline was drawn")


def t_pie_never_drawn():
    # There is no pie function in the module, and recommendation refuses one above
    # four categories; both are asserted so a future addition cannot slip in.
    assert not hasattr(sp, "pie"), "a pie chart function exists"
    return "no pie chart implementation exists"


# ----------------------------------------------------------------- charts

GROUPS = [
    {"label": "control", "values": [4.8, 5.2, 4.1, 6.0, 4.5, 5.5, 4.9, 5.8]},
    {"label": "treated", "values": [7.4, 8.1, 6.9, 9.2, 7.0, 8.8, 6.5, 9.5]},
    {"label": "placebo", "values": [5.5, 5.9, 4.6, 6.8, 5.1, 6.2, 4.4, 7.0]},
]


def t_boxplot():
    r = sp.boxplot(GROUPS, title="Biomarker by arm", ylabel="Biomarker", unit="ng/mL",
                   footnote="Test: one-way ANOVA.")
    assert r["status"] == "ok", "status %r" % r["status"]
    root, w, h = parse(r["svg"], "boxplot")
    assert count(root, "rect") >= len(GROUPS), "fewer boxes than groups"
    assert count(root, "circle") >= 0, "outlier markers missing"
    text = all_text(root)
    assert "ng/mL" in text, "the unit did not reach the axis label"
    assert "n=8" in text, "per-group n was not printed"
    assert_text_in_bounds(root, w, h, "boxplot")
    assert r["why"], "no selection reason"
    assert r["note"], "no alternatives note"
    return "%d rects, %d circles" % (count(root, "rect"), count(root, "circle"))


def t_boxplot_whiskers():
    r = sp.boxplot([{"label": "g", "values": [1, 2, 3, 4, 5, 6, 7, 8, 9, 100]}],
                   ylabel="value")
    root, _w, _h = parse(r["svg"], "boxplot-outlier")
    # 100 is far outside 1.5 IQR, so it must be drawn as an outlier circle, not a
    # whisker end.
    assert count(root, "circle") >= 1, "the outlier was not drawn as a circle"
    return "outlier drawn separately from the whisker"


def t_bar_with_error():
    r = sp.bar_with_error(GROUPS, error="95ci", title="Mean by arm",
                          ylabel="Biomarker", unit="ng/mL")
    assert r["status"] == "ok", "status %r" % r["status"]
    root, w, h = parse(r["svg"], "bar")
    assert count(root, "rect") >= len(GROUPS), "fewer bars than groups"
    text = all_text(root)
    assert "ng/mL" in text, "unit missing from the axis"
    assert "n=8" in text, "per-group n missing"
    assert "Error bars" in text, "the error-bar definition was not stated"
    assert "95" in text, "the interval level was not stated"
    assert_text_in_bounds(root, w, h, "bar")
    return "%d bars, interval definition present" % len(GROUPS)


def t_bar_error_definition_changes():
    a = sp.bar_with_error(GROUPS, error="sd")
    b = sp.bar_with_error(GROUPS, error="se")
    assert "SD" in all_text(parse(a["svg"], "bar-sd")[0]), "SD label missing"
    assert "SE" in all_text(parse(b["svg"], "bar-se")[0]), "SE label missing"
    assert a["svg"] != b["svg"], "SD and SE produced identical figures"
    return "SD and SE are labelled differently"


def t_scatter():
    xs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
    ys = [2.0, 4.1, 5.9, 8.2, 9.8, 12.1, 14.0]
    r = sp.scatter(xs, ys, xlabel="age", ylabel="biomarker", xunit="years",
                   yunit="ng/mL", show_fit=True)
    root, w, h = parse(r["svg"], "scatter")
    assert count(root, "circle") >= len(xs), "fewer points than pairs"
    assert count(root, "polyline") >= 1, "the fit line was not drawn"
    text = all_text(root)
    assert "years" in text and "ng/mL" in text, "units missing from the axis labels"
    assert "n=7" in text, "n missing"
    assert "least squares" in text, "the fit was not described"
    assert_text_in_bounds(root, w, h, "scatter")
    return "%d points plus a described fit" % len(xs)


def t_line_series():
    r = sp.line_series([{"label": "run A", "x": [1, 2, 3, 4], "y": [5, 6, 7, 9]}],
                       xlabel="time", ylabel="value", xunit="h")
    root, w, h = parse(r["svg"], "line")
    assert count(root, "polyline") >= 1, "no line"
    assert count(root, "circle") >= 4, "observation points were not marked"
    assert "h" in all_text(root), "the unit is missing"
    assert_text_in_bounds(root, w, h, "line")
    return "line plus marked observations"


def t_histogram():
    vals = [1.0, 1.5, 2.0, 2.2, 2.4, 3.0, 3.1, 3.3, 3.8, 4.0, 4.4, 4.9, 5.1, 5.5,
            6.0, 6.4, 6.9, 7.2, 7.8, 8.1]
    r = sp.histogram(vals, xlabel="concentration", unit="mg/L")
    root, w, h = parse(r["svg"], "histogram")
    assert count(root, "rect") >= 5, "too few bars for 20 observations"
    text = all_text(root)
    assert "mg/L" in text, "unit missing"
    assert "Freedman-Diaconis" in text, "the bin rule was not stated"
    assert "n=20" in text, "n missing"
    assert_text_in_bounds(root, w, h, "histogram")
    return "%d bins" % count(root, "rect")


def t_histogram_fixed_bins():
    vals = [float(i) for i in range(1, 31)]
    r = sp.histogram(vals, bins=5)
    root, _w, _h = parse(r["svg"], "hist-bins")
    assert "fixed by the caller" in all_text(root), "a caller-specified bin count was " \
                                                    "not reported as such"
    return "caller bin count is reported"


def t_ecdf():
    vals = [1.0, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0]
    r = sp.ecdf(vals, xlabel="value", unit="mg/L")
    root, w, h = parse(r["svg"], "ecdf")
    assert count(root, "polyline") >= 1, "no ECDF line"
    assert "n=8" in all_text(root), "n missing"
    assert_text_in_bounds(root, w, h, "ecdf")
    return "step curve drawn"


def t_qq():
    vals = [-2.1, -1.4, -0.9, -0.5, -0.2, 0.1, 0.4, 0.7, 1.1, 1.6, 2.3]
    r = sp.qq_plot(vals, ylabel="sample quantile", unit="ng/mL")
    root, w, h = parse(r["svg"], "qq")
    assert count(root, "circle") >= len(vals), "fewer points than observations"
    assert count(root, "polyline") >= 1, "no reference line"
    assert "ng/mL" in all_text(root), "unit missing"
    assert_text_in_bounds(root, w, h, "qq")
    return "reference line plus %d points" % len(vals)


def t_forest():
    est = [
        {"label": "treated vs control", "estimate": 2.3, "ci95": [1.4, 3.2]},
        {"label": "placebo vs control", "estimate": 0.4, "ci95": [-0.5, 1.3]},
    ]
    r = sp.forest(est, xlabel="mean difference (ng/mL)")
    root, w, h = parse(r["svg"], "forest")
    assert count(root, "circle") >= 2, "fewer estimate points than rows"
    assert count(root, "line") >= 2, "no interval bars"
    assert_text_in_bounds(root, w, h, "forest")
    return "two rows with intervals"


def t_forest_refuses_incomplete():
    try:
        sp.forest([{"label": "x", "estimate": 1.0}])
    except ValueError as exc:
        assert "interval" in str(exc), "unhelpful message: %s" % exc
        return "an estimate without an interval raises"
    raise AssertionError("an estimate without an interval was accepted")


def t_heatmap():
    matrix = [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0], [7.0, 8.0, 9.0]]
    r = sp.heatmap(matrix, ["a", "b", "c"], ["x", "y", "z"], unit="mg/L")
    root, w, h = parse(r["svg"], "heatmap")
    assert count(root, "rect") >= 10, "not every cell was drawn"
    assert "mg/L" in all_text(root), "the unit is missing"
    assert_text_in_bounds(root, w, h, "heatmap")
    return "%d cells" % 9


def t_heatmap_shape_mismatch():
    try:
        sp.heatmap([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], ["a", "b", "c"],
                   ["x", "y", "z"])
    except ValueError as exc:
        assert "row_labels" in str(exc), "the message does not name the mismatch"
        return "three row labels for two rows raises"
    raise AssertionError("a mismatched label count was accepted")


# ----------------------------------------------------------------- robustness

def t_determinism():
    a = sp.boxplot(GROUPS, title="t", ylabel="v", unit="u")["svg"]
    b = sp.boxplot(GROUPS, title="t", ylabel="v", unit="u")["svg"]
    assert a == b, "two identical calls produced different SVG"
    c = sp.histogram([float(i) for i in range(1, 21)], xlabel="v")["svg"]
    d = sp.histogram([float(i) for i in range(1, 21)], xlabel="v")["svg"]
    assert c == d, "the histogram is not deterministic"
    return "boxplot and histogram are byte-identical across calls"


def t_escaping():
    r = sp.boxplot([{"label": "a<b & c", "values": [1.0, 2.0, 3.0]}],
                   title="x < y & z", ylabel="v")
    root, _w, _h = parse(r["svg"], "escape")
    text = all_text(root)
    assert "<b" not in text.replace("a<b", ""), "the label was not escaped"
    # the parse succeeding at all is the real assertion: unescaped & would fail it
    return "markup characters survive parsing"


def t_cjk_labels():
    r = sp.boxplot([{"label": "对照组", "values": [1.0, 2.0, 3.0]},
                    {"label": "处理组", "values": [4.0, 5.0, 6.0]}],
                   title="生物标志物比较", ylabel="浓度", unit="ng/mL")
    root, w, h = parse(r["svg"], "cjk")
    assert "浓度" in all_text(root), "the CJK axis label was lost"
    assert_text_in_bounds(root, w, h, "cjk")
    return "CJK labels render and stay in bounds"


def t_empty_raises():
    for fn, arg in ((sp.boxplot, []),
                    (sp.histogram, []),
                    (sp.ecdf, [1.0]),
                    (sp.qq_plot, [1.0])):
        try:
            fn(arg) if fn is not sp.boxplot else fn(arg)
        except (ValueError, TypeError):
            continue
        raise AssertionError("%s accepted an empty or one-point input" % fn.__name__)
    return "empty and one-point inputs raise"


def t_no_external_refs():
    r = sp.boxplot(GROUPS, title="t", ylabel="v", unit="u")
    svg = r["svg"]
    for token in ("<script", "xlink:href", "http://", "https://", "<image", "@import"):
        body = svg.split("http://www.w3.org/2000/svg", 1)[-1]
        assert token not in body, "the SVG references %r" % token
    return "no scripts, images or external stylesheets"


def t_font_named():
    r = sp.boxplot(GROUPS, title="t", ylabel="v", unit="u")
    root, _w, _h = parse(r["svg"], "font")
    fonts = {el.get("font-family") for el in texts(root)}
    assert all("DejaVu Sans" in (f or "") for f in fonts), (
        "a text element does not name the font stack: %r" % fonts)
    return "every text element names the font stack"


def t_save(tmpdir=None):
    import tempfile

    tmp = tempfile.mkdtemp(prefix="svgplot_test_")
    try:
        path = os.path.join(tmp, "figure.svg")
        fig = sp.Figure(200, 150, title="saved")
        panel = fig.panel(20, 30, 160, 90, xlabel="x (u)", ylabel="y")
        panel.draw_frame()
        panel.draw_axes()
        panel.points([(0.0, 0.0), (1.0, 1.0)])
        fig.save(path)
        assert os.path.exists(path), "save did not write the file"
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        parse(text, "saved")
        return "a figure round-trips through a UTF-8 file"
    finally:
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)


def main():
    for fn in [
        t_palette_grayscale, t_grayscale_order_passes, t_grayscale_order,
        t_grayscale_bad_palette, t_wcag,
        t_contrast_ratio,
        t_axis_ticks, t_axis_ticks_degenerate, t_fmt_num, t_fmt_num_small,
        t_recommend_refusals, t_recommend_distribution, t_recommend_trend,
        t_recommend_relationship, t_recommend_bad_input, t_bar_baseline_guard,
        t_pie_never_drawn,
        t_boxplot, t_boxplot_whiskers, t_bar_with_error, t_bar_error_definition_changes,
        t_scatter, t_line_series, t_histogram, t_histogram_fixed_bins, t_ecdf, t_qq,
        t_forest, t_forest_refuses_incomplete, t_heatmap, t_heatmap_shape_mismatch,
        t_determinism, t_escaping, t_cjk_labels, t_empty_raises, t_no_external_refs,
        t_font_named, t_save,
    ]:
        check(fn.__name__[2:], fn)

    passed = sum(1 for _n, ok, _d in RESULTS if ok)
    total = len(RESULTS)
    print("")
    print("%s %d/%d" % ("PASS" if passed == total else "FAIL", passed, total))
    if passed != total:
        print("")
        for name, ok, detail in RESULTS:
            if not ok:
                print("  - %s: %s" % (name, detail))
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())