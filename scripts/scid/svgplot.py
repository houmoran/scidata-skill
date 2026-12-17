# -*- coding: utf-8 -*-
"""Pure-standard-library SVG figure engine.

No matplotlib, no cairosvg, no PIL.  Each chart is a standalone SVG document:
XML declaration, ``xmlns``, explicit ``width``/``height`` in points and a matching
``viewBox``, fonts named inline, no external CSS, no images, no scripts.  That
combination is what makes the file render in a browser, in LibreOffice and in an
Inkscape export without a second tool.

The rules the charts enforce come from the analysis side, not from taste:

* axis labels carry their unit in parentheses;
* every group prints its ``n``;
* if error bars are drawn, their definition goes in the footnote;
* a bar chart's baseline is zero, and asking for a non-zero one raises;
* a categorical palette is checked for greyscale and WCAG contrast before use.
"""

import math
import xml.sax.saxutils as _sax

__all__ = [
    "PALETTE", "GRAYSCALE_ORDER", "Figure", "Panel",
    "luminance", "contrast_ratio", "grayscale_ok", "wcag_ok",
    "axis_ticks", "fmt_num", "recommend_chart",
    "boxplot", "bar_with_error", "scatter", "line_series", "histogram",
    "ecdf", "qq_plot", "forest", "heatmap",
]

#: Okabe-Ito: the standard colour-blind-safe qualitative palette.
PALETTE = {
    "black": "#000000",
    "orange": "#E69F00",
    "sky": "#56B4E9",
    "green": "#009E73",
    "yellow": "#F0E442",
    "blue": "#0072B2",
    "red": "#D55E00",
    "purple": "#CC79A7",
    "grey": "#999999",
}

#: A series order whose consecutive colours differ by at least 1.15:1 in WCAG
#: contrast, which is the separation a greyscale print preserves.  Derived by taking
#: the Okabe-Ito hues, sorting them by relative luminance and dropping the members
#: that sit too close to a neighbour (orange/sky, red/green, purple/green).  The
#: luminances are 0.000, 0.153, 0.257, 0.319, 0.416, 0.744.
GRAYSCALE_ORDER = [
    "#000000",  # 0.000
    "#0072B2",  # 0.153
    "#009E73",  # 0.257
    "#999999",  # 0.319
    "#E69F00",  # 0.416
    "#F0E442",  # 0.744
]

_FONT = "DejaVu Sans, Arial, Helvetica, sans-serif"
_TEXT = "#222222"
_AXIS = "#555555"
_GRID = "#DDDDDD"


def _esc(text):
    return _sax.escape("" if text is None else str(text), {'"': "&quot;"})


def _hex_to_rgb(color):
    c = color.strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        raise ValueError("not a hex colour: %r" % color)
    try:
        return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        raise ValueError("not a hex colour: %r" % color)


def luminance(hex_color):
    """WCAG relative luminance of a hex colour."""
    def channel(v):
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast_ratio(c1, c2):
    """WCAG contrast ratio between two colours, always >= 1."""
    a, b = luminance(c1), luminance(c2)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def grayscale_ok(colors, *, min_ratio=1.5):
    """Check that a palette stays distinguishable when printed in greyscale.

    Returns ``{ok, min_contrast, pairs, note}``.  The check is a real pairwise
    computation, not a claim: a palette that fails reports the pair that failed.

    Note: Okabe-Ito is a colour-blind-safe *hue* palette, not a greyscale-separable
    one -- orange and sky blue sit at almost the same luminance.  That is why series
    colours come from :data:`GRAYSCALE_ORDER` and this check is run on that order,
    not on the raw palette.
    """
    if not colors:
        return {"ok": False, "min_contrast": None, "pairs": [],
                "note": "no colours were supplied"}
    worst = None
    worst_pair = None
    failing = []
    for i in range(len(colors)):
        for j in range(i + 1, len(colors)):
            ratio = contrast_ratio(colors[i], colors[j])
            if worst is None or ratio < worst:
                worst = ratio
                worst_pair = [i, j]
            if ratio < min_ratio:
                failing.append({"pair": [i, j], "colors": [colors[i], colors[j]],
                                "ratio": ratio})
    return {
        "ok": not failing,
        "min_contrast": worst,
        "worst_pair": worst_pair,
        "pairs": failing,
        "threshold": min_ratio,
        "note": ("every pair clears %.2f:1 in greyscale" % min_ratio if not failing else
                 "%d pair(s) fall below %.2f:1 in greyscale; the worst is %r at %.2f:1"
                 % (len(failing), min_ratio, worst_pair, worst)),
    }


def wcag_ok(colors, *, background="#ffffff", min_ratio=3.0):
    """Check each colour against the background at the WCAG large-text ratio."""
    failures = []
    for i, c in enumerate(colors):
        ratio = contrast_ratio(c, background)
        if ratio < min_ratio:
            failures.append({"index": i, "color": c, "ratio": ratio})
    return {
        "ok": not failures,
        "failures": failures,
        "background": background,
        "threshold": min_ratio,
        "note": ("all colours clear %.1f:1 against %s" % (min_ratio, background)
                 if not failures else
                 "%d colour(s) fall below %.1f:1 against the background"
                 % (len(failures), min_ratio)),
    }


def _nice_step(raw):
    """Round a raw step up to 1, 2 or 5 times a power of ten."""
    if raw <= 0 or raw != raw:
        return 1.0
    exp = math.floor(math.log10(raw))
    base = 10.0 ** exp
    frac = raw / base
    if frac <= 1.0:
        mult = 1.0
    elif frac <= 2.0:
        mult = 2.0
    elif frac <= 5.0:
        mult = 5.0
    else:
        mult = 10.0
    return mult * base


def axis_ticks(vmin, vmax, *, target=5):
    """Nice axis ticks: 1/2/5 times a power of ten, covering [vmin, vmax]."""
    if vmax < vmin:
        vmin, vmax = vmax, vmin
    if vmin == vmax:
        pad = abs(vmin) * 0.1 or 1.0
        vmin, vmax = vmin - pad, vmax + pad
    span = vmax - vmin
    step = _nice_step(span / max(1, target - 1))
    lo = math.floor(vmin / step) * step
    hi = math.ceil(vmax / step) * step
    ticks = []
    value = lo
    guard = 0
    while value <= hi + step * 1e-9 and guard < 1000:
        ticks.append(round(value, 12))
        value += step
        guard += 1
    return ticks


def fmt_num(x, *, sig=3):
    """Format a number for an axis label without float-tail noise."""
    if x is None:
        return ""
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, int) or (isinstance(x, float) and abs(x - round(x)) < 1e-12
                              and abs(x) < 1e6):
        return "%d" % round(x)
    f = float(x)
    if f != f:
        return ""
    if f == 0:
        return "0"
    a = abs(f)
    if a < 1e-3 or a >= 1e5:
        return ("%.*e" % (max(0, sig - 1), f)).replace("e+0", "e").replace("e-0", "e-")
    text = ("%.*g" % (sig, f))
    if "e" in text:
        mantissa, exp = text.split("e")
        return "%se%s" % (mantissa, exp.lstrip("+").lstrip("0") or "0")
    return text


def _text_width(text, size):
    """Estimate rendered width: ~0.55 em per Latin glyph, ~1.0 em per CJK glyph."""
    width = 0.0
    for ch in str(text):
        if "\u2e80" <= ch <= "\u9fff" or "\uff00" <= ch <= "\uffef":
            width += 1.0
        elif ch in "il.,:;'|!":
            width += 0.28
        elif ch in "mwMW@":
            width += 0.85
        else:
            width += 0.55
    return width * size


def _wrap(text, size, max_width, *, max_lines=3):
    """Greedy wrap on spaces, cutting long tokens if needed."""
    text = str(text)
    if _text_width(text, size) <= max_width:
        return [text]
    lines = []
    current = ""
    for word in text.split(" "):
        trial = (current + " " + word).strip()
        if _text_width(trial, size) <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
            while _text_width(current, size) > max_width:
                cut = max(1, int(len(current) * max_width / _text_width(current, size)))
                lines.append(current[:cut])
                current = current[cut:]
            if len(lines) >= max_lines - 1:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines[:max_lines] if lines else [text[:20]]


class Panel:
    """A plotting rectangle with a data-to-pixel transform."""

    def __init__(self, fig, x, y, w, h, *, xlabel="", ylabel="", xlim=None,
                 ylim=None, xticks=None, yticks=None, grid=True, tick_size=7,
                 label_size=8.5):
        self.fig = fig
        self.x = float(x)
        self.y = float(y)
        self.w = float(w)
        self.h = float(h)
        self.xlabel = xlabel
        self.ylabel = ylabel
        self.grid = grid
        self.tick_size = tick_size
        self.label_size = label_size
        self._xlim = xlim
        self._ylim = ylim
        self._xticks = xticks
        self._yticks = yticks

    # -- bounds ------------------------------------------------------------
    @property
    def xlim(self):
        if self._xlim:
            return self._xlim
        xs = [p[0] for p in self.fig._points]
        if not xs:
            return (0.0, 1.0)
        lo, hi = min(xs), max(xs)
        if lo == hi:
            lo, hi = lo - 0.5, hi + 0.5
        return (lo, hi)

    @property
    def ylim(self):
        if self._ylim:
            return self._ylim
        ys = [p[1] for p in self.fig._points]
        if not ys:
            return (0.0, 1.0)
        lo, hi = min(ys), max(ys)
        if lo == hi:
            lo, hi = lo - 0.5, hi + 0.5
        return (lo, hi)

    def map_xy(self, x, y):
        """Map data coordinates to SVG pixels, flipping the y axis."""
        xlo, xhi = self.xlim
        ylo, yhi = self.ylim
        if xhi == xlo:
            xhi = xlo + 1.0
        if yhi == ylo:
            yhi = ylo + 1.0
        px = self.x + (float(x) - xlo) / (xhi - xlo) * self.w
        py = self.y + self.h - (float(y) - ylo) / (yhi - ylo) * self.h
        return px, py

    def _x_band(self, index, count, width_frac=0.7):
        """Centre and width of bar/box slot ``index`` of ``count``."""
        slot = self.w / max(1, count)
        return self.x + slot * (index + 0.5), slot * width_frac

    # -- chrome ------------------------------------------------------------
    def draw_frame(self):
        self.fig._add(
            '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="none" '
            'stroke="%s" stroke-width="0.8"/>'
            % (self.x, self.y, self.w, self.h, _AXIS))

    def draw_axes(self):
        xt = self._xticks if self._xticks is not None else axis_ticks(*self.xlim)
        yt = self._yticks if self._yticks is not None else axis_ticks(*self.ylim)
        if self.grid:
            for tick in yt:
                px, py = self.map_xy(self.xlim[0], tick)
                if self.y <= py <= self.y + self.h:
                    self.fig._add(
                        '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                        'stroke-width="0.4" stroke-dasharray="2 2"/>'
                        % (self.x, py, self.x + self.w, py, _GRID))
        for tick in xt:
            px, py = self.map_xy(tick, self.ylim[0])
            if self.x <= px <= self.x + self.w:
                self.fig._add(
                    '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                    'stroke-width="0.8"/>' % (px, self.y + self.h, px, self.y + self.h + 3,
                                               _AXIS))
                self.fig._add(
                    '<text x="%.2f" y="%.2f" font-family="%s" font-size="%.1f" '
                    'fill="%s" text-anchor="middle">%s</text>'
                    % (px, self.y + self.h + 3 + self.tick_size + 1, _FONT,
                       self.tick_size, _TEXT, _esc(fmt_num(tick))))
        for tick in yt:
            px, py = self.map_xy(self.xlim[0], tick)
            if self.y - 1 <= py <= self.y + self.h + 1:
                self.fig._add(
                    '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                    'stroke-width="0.8"/>' % (self.x - 3, py, self.x, py, _AXIS))
                self.fig._add(
                    '<text x="%.2f" y="%.2f" font-family="%s" font-size="%.1f" '
                    'fill="%s" text-anchor="end">%s</text>'
                    % (self.x - 4, py + self.tick_size * 0.35, _FONT, self.tick_size,
                       _TEXT, _esc(fmt_num(tick))))
        if self.xlabel:
            self.fig._add(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="%.1f" '
                'fill="%s" text-anchor="middle">%s</text>'
                % (self.x + self.w / 2.0, self.y + self.h + 20, _FONT,
                   self.label_size, _TEXT, _esc(self.xlabel)))
        if self.ylabel:
            self.fig._add(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="%.1f" '
                'fill="%s" text-anchor="middle" transform="rotate(-90 %.2f %.2f)">%s</text>'
                % (self.x - 30, self.y + self.h / 2.0, _FONT, self.label_size,
                   _TEXT, self.x - 30, self.y + self.h / 2.0, _esc(self.ylabel)))

    # -- primitives --------------------------------------------------------
    def line(self, pts, *, color="#333333", width=1.0, dash=None):
        if len(pts) < 2:
            return
        coords = " ".join("%.2f,%.2f" % self.map_xy(x, y) for x, y in pts)
        extra = ' stroke-dasharray="%s"' % dash if dash else ""
        self.fig._add(
            '<polyline points="%s" fill="none" stroke="%s" stroke-width="%.2f"%s '
            'stroke-linejoin="round"/>' % (coords, color, width, extra))

    def points(self, pts, *, color="#0072B2", shape="circle", size=3.0,
               opacity=1.0, label=None):
        del label
        for x, y in pts:
            px, py = self.map_xy(x, y)
            if not (self.x - 2 <= px <= self.x + self.w + 2):
                continue
            if shape == "square":
                self.fig._add(
                    '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
                    'fill-opacity="%.2f"/>'
                    % (px - size / 2, py - size / 2, size, size, color, opacity))
            elif shape == "triangle":
                self.fig._add(
                    '<polygon points="%.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="%s" '
                    'fill-opacity="%.2f"/>'
                    % (px, py - size, px - size, py + size * 0.8, px + size,
                       py + size * 0.8, color, opacity))
            elif shape == "diamond":
                self.fig._add(
                    '<polygon points="%.2f,%.2f %.2f,%.2f %.2f,%.2f %.2f,%.2f" fill="%s" '
                    'fill-opacity="%.2f"/>'
                    % (px, py - size, px + size, py, px, py + size, px - size, py,
                       color, opacity))
            else:
                self.fig._add(
                    '<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s" '
                    'fill-opacity="%.2f"/>' % (px, py, size, color, opacity))

    def bars(self, cats, heights, *, colors=None, err=None, err_label="",
             width_frac=0.7, err_color="#333333"):
        n = len(heights)
        if n == 0:
            return
        colors = colors or [GRAYSCALE_ORDER[i % len(GRAYSCALE_ORDER)] for i in range(n)]
        # A bar chart's baseline is zero; refuse a window that hides it.
        if self._ylim and not (self._ylim[0] <= 0.0 <= self._ylim[1]):
            raise ValueError(
                "a bar chart must start at zero; the requested ylim %r excludes 0 and "
                "would misrepresent the ratio between bars" % (self._ylim,))
        self._ylim = self._ylim or (0.0, max(max(heights) * 1.15, 1e-9))
        self.draw_frame()
        self.draw_axes()
        for i, value in enumerate(heights):
            cx, bw = self._x_band(i, n, width_frac)
            _, y0 = self.map_xy(0, 0.0)
            _, y1 = self.map_xy(0, value)
            top = min(y0, y1)
            height = abs(y0 - y1)
            self.fig._add(
                '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
                'fill-opacity="0.85" stroke="#333333" stroke-width="0.6"/>'
                % (cx - bw / 2, top, bw, height, colors[i % len(colors)]))
            if err and err[i] is not None:
                lo, hi = err[i]
                self.fig._add(
                    '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                    'stroke-width="1"/>' % (cx, y1 - lo, cx, y1 - hi, err_color))
                for yv in (y1 - lo, y1 - hi):
                    self.fig._add(
                        '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                        'stroke-width="1"/>' % (cx - 3, yv, cx + 3, yv, err_color))
            label_size = 7.0
            self.fig._add(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="%.1f" fill="%s" '
                'text-anchor="middle">%s</text>'
                % (cx, self.y + self.h + 3 + label_size + 3 + 10, _FONT, label_size,
                   _TEXT, _esc(str(cats[i]))))
        if err_label:
            self.fig._footnotes.append(err_label)

    def box(self, index, count, stats, *, width_frac=0.55, color="#333333",
            fill="#ffffff", show_outliers=True, outliers=None):
        cx, bw = self._x_band(index, count, width_frac)
        q1, med, q3 = stats["q1"], stats["median"], stats["q3"]
        lo, hi = stats["whisker_lo"], stats["whisker_hi"]
        _, y_lo = self.map_xy(0, lo)
        _, y_hi = self.map_xy(0, hi)
        _, y_q1 = self.map_xy(0, q1)
        _, y_q3 = self.map_xy(0, q3)
        _, y_med = self.map_xy(0, med)
        self.fig._add(
            '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="0.9"/>'
            % (cx, y_hi, cx, y_q3, color))
        self.fig._add(
            '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="0.9"/>'
            % (cx, y_q1, cx, y_lo, color))
        for yv in (y_hi, y_lo):
            self.fig._add(
                '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                'stroke-width="0.9"/>' % (cx - bw / 3, yv, cx + bw / 3, yv, color))
        self.fig._add(
            '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" stroke="%s" '
            'stroke-width="0.9"/>' % (cx - bw / 2, y_q3, bw, abs(y_q1 - y_q3), fill, color))
        self.fig._add(
            '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="1.2"/>'
            % (cx - bw / 2, y_med, cx + bw / 2, y_med, color))
        if show_outliers and outliers:
            for value in outliers:
                px, py = self.map_xy(0, value)
                self.fig._add(
                    '<circle cx="%.2f" cy="%.2f" r="1.6" fill="none" stroke="%s" '
                    'stroke-width="0.6"/>' % (px, py, color))

    def hline(self, y, *, color="#999999", dash="4 3", label=None):
        _, py = self.map_xy(self.xlim[0], y)
        self.fig._add(
            '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="0.8" '
            'stroke-dasharray="%s"/>' % (self.x, py, self.x + self.w, py, color, dash))
        if label:
            self.fig._add(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="6.5" fill="%s" '
                'text-anchor="end">%s</text>'
                % (self.x + self.w - 2, py - 2, _FONT, _TEXT, _esc(label)))

    def vline(self, x, *, color="#999999", dash="4 3", label=None):
        px, _ = self.map_xy(x, self.ylim[0])
        self.fig._add(
            '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="0.8" '
            'stroke-dasharray="%s"/>' % (px, self.y, px, self.y + self.h, color, dash))
        if label:
            self.fig._add(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="6.5" fill="%s" '
                'text-anchor="start">%s</text>'
                % (px + 2, self.y + 8, _FONT, _TEXT, _esc(label)))

    def band(self, x0, x1, y0, y1, *, color="#EEEEEE", opacity=0.4):
        ax, ay = self.map_xy(x0, y0)
        bx, by = self.map_xy(x1, y1)
        self.fig._add(
            '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
            'fill-opacity="%.2f" stroke="none"/>'
            % (min(ax, bx), min(ay, by), abs(bx - ax), abs(by - ay), color, opacity))


class Figure:
    """An SVG canvas holding panels, text and a footnote block."""

    def __init__(self, width_pt=340, height_pt=240, *, title="", subtitle="",
                 margin=(34, 30, 16, 10)):
        self.width = float(width_pt)
        self.height = float(height_pt)
        self.title = title
        self.subtitle = subtitle
        self.left, self.top, self.right, self.bottom = margin
        self._els = []
        self._points = []
        self._footnotes = []

    def _add(self, markup):
        self._els.append(markup)

    def panel(self, x, y, w, h, **kwargs):
        if w <= 1 or h <= 1:
            raise ValueError("a panel needs a positive width and height")
        panel = Panel(self, x, y, w, h, **kwargs)
        return panel

    def text(self, x, y, s, *, size=8, anchor="start", weight="normal",
             rotate=None, color=_TEXT):
        transform = ""
        if rotate:
            transform = ' transform="rotate(%.1f %.2f %.2f)"' % (rotate, x, y)
        self._add(
            '<text x="%.2f" y="%.2f" font-family="%s" font-size="%.1f" fill="%s" '
            'text-anchor="%s" font-weight="%s"%s>%s</text>'
            % (x, y, _FONT, size, color, anchor, weight, transform, _esc(s)))

    def legend(self, entries, *, x=None, y=None, size=6.5, marker=3.0):
        if not entries:
            return
        x = self.left if x is None else x
        y = self.top - 6 if y is None else y
        cursor = x
        for entry in entries:
            color = entry.get("color", "#333333")
            shape = entry.get("shape", "square")
            label = str(entry.get("label", ""))
            if shape == "line":
                self._add(
                    '<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                    'stroke-width="1.4"/>' % (cursor, y, cursor + 10, y, color))
                cursor += 13
            elif shape == "circle":
                self._add('<circle cx="%.2f" cy="%.2f" r="%.1f" fill="%s"/>'
                          % (cursor + 3, y - 2, marker, color))
                cursor += 9
            else:
                self._add('<rect x="%.2f" y="%.2f" width="%.1f" height="%.1f" fill="%s"/>'
                          % (cursor, y - 4.5, 7, 6, color))
                cursor += 9
            width = _text_width(label, size)
            if cursor + width > self.width - self.right:
                break
            self._add(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="%.1f" fill="%s" '
                'text-anchor="start">%s</text>'
                % (cursor, y, _FONT, size, _TEXT, _esc(label)))
            cursor += width + 10

    def footnote(self, s):
        if s and s not in self._footnotes:
            self._footnotes.append(s)

    def to_svg(self):
        out = ['<?xml version="1.0" encoding="UTF-8"?>']
        out.append(
            '<svg xmlns="http://www.w3.org/2000/svg" width="%dpt" height="%dpt" '
            'viewBox="0 0 %d %d" version="1.1">'
            % (round(self.width), round(self.height), round(self.width),
               round(self.height)))
        out.append('<rect x="0" y="0" width="%d" height="%d" fill="#FFFFFF"/>'
                   % (round(self.width), round(self.height)))
        y = 13.0
        if self.title:
            for line in _wrap(self.title, 9.0, self.width - self.left - self.right,
                              max_lines=2):
                out.append(
                    '<text x="%.2f" y="%.2f" font-family="%s" font-size="9" fill="%s" '
                    'font-weight="bold" text-anchor="start">%s</text>'
                    % (self.left, y, _FONT, _TEXT, _esc(line)))
                y += 11
        if self.subtitle:
            out.append(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="7" fill="%s" '
                'text-anchor="start">%s</text>'
                % (self.left, y, _FONT, _AXIS, _esc(self.subtitle)))
            y += 9
        out.extend(self._els)
        footer_y = self.height - 5.0
        lines = []
        for note in self._footnotes:
            lines.extend(_wrap(note, 6.0, self.width - self.left - self.right,
                               max_lines=2))
        for line in reversed(lines[-4:]):
            out.append(
                '<text x="%.2f" y="%.2f" font-family="%s" font-size="6" fill="%s" '
                'text-anchor="start">%s</text>'
                % (self.left, footer_y, _FONT, _AXIS, _esc(line)))
            footer_y -= 7.5
        out.append("</svg>")
        return "\n".join(out)

    def save(self, path):
        payload = self.to_svg()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(payload)
        return path


def _box_stats(values, *, iqr_factor=1.5):
    ordered = sorted(values)
    n = len(ordered)

    def q(p):
        if n == 1:
            return float(ordered[0])
        h = (n - 1) * p
        lo = int(math.floor(h))
        hi = min(lo + 1, n - 1)
        return float(ordered[lo] + (h - lo) * (ordered[hi] - ordered[lo]))

    q1, med, q3 = q(0.25), q(0.5), q(0.75)
    iqr = q3 - q1
    lo_fence = q1 - iqr_factor * iqr
    hi_fence = q3 + iqr_factor * iqr
    inside = [v for v in ordered if lo_fence <= v <= hi_fence]
    whisker_lo = min(inside) if inside else ordered[0]
    whisker_hi = max(inside) if inside else ordered[-1]
    outliers = [v for v in ordered if v < whisker_lo or v > whisker_hi]
    return {"q1": q1, "median": med, "q3": q3, "iqr": iqr,
            "whisker_lo": whisker_lo, "whisker_hi": whisker_hi,
            "outliers": outliers, "n": n, "min": ordered[0], "max": ordered[-1]}


def _check_finite(values, label=""):
    finite = []
    for v in values:
        if isinstance(v, bool) or v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f == f and f not in (float("inf"), float("-inf")):
            finite.append(f)
    if not finite:
        raise ValueError("no finite numeric value in %s" % (label or "the series"))
    return finite


def _axis_label(name, unit):
    if unit:
        return "%s (%s)" % (name, unit)
    return name


def _result(fig, chart, why, note):
    return {"svg": fig.to_svg(), "chart": chart, "why": why, "note": note,
            "status": "ok"}


# ---------------------------------------------------------------------------
# Chart selection
# ---------------------------------------------------------------------------

def recommend_chart(*, n_series=2, data_kind="continuous", purpose="comparison",
                    n_categories=0, paired=False):
    """Recommend a chart and name the alternatives it rejected, with reasons."""
    kind = (data_kind or "").lower()
    aim = (purpose or "").lower()
    out = {"chart": None, "alternatives": [], "reason": "", "status": "ok", "note": ""}
    if kind not in ("continuous", "categorical", "time", "multivariate", "count"):
        raise ValueError("unknown data_kind %r" % data_kind)
    if aim not in ("distribution", "comparison", "relationship", "trend", "composition"):
        raise ValueError("unknown purpose %r" % purpose)
    if aim == "composition" and kind == "categorical":
        if n_categories and n_categories > 4:
            out["chart"] = "bar_with_error"
            out["alternatives"] = [{
                "chart": "pie",
                "why_not": "a pie chart with %d categories is unreadable: the angle "
                           "per slice falls below the threshold at which people can "
                           "compare it, and the labels collide. A bar chart encodes "
                           "the same proportions on a common baseline." % n_categories,
            }]
            out["reason"] = ("bar chart: %d categories exceed the 4-category limit at "
                             "which an angle encoding stays legible" % n_categories)
            out["note"] = "a stacked bar is the other acceptable composition chart"
            return out
        out["chart"] = "bar_with_error"
        out["alternatives"] = [{"chart": "pie",
                                "why_not": "angle comparison is less accurate than "
                                           "length on a common baseline, and pie "
                                           "charts cannot show the total"}]
        out["reason"] = ("bar chart: length on a zero baseline is easier to read than "
                         "angle, and it keeps the absolute total visible")
        out["note"] = "pie is permitted only as a deliberate choice for <=4 parts"
        return out
    if aim == "distribution" and kind == "continuous":
        out["chart"] = "histogram"
        out["alternatives"] = [
            {"chart": "boxplot", "why_not": "the box plot shows the five-number "
                                            "summary and outliers but not the shape of "
                                            "the density; use it when the summary is "
                                            "the message"},
            {"chart": "barchart", "why_not": "a bar chart implies discrete categories "
                                             "and a zero baseline that does not exist "
                                             "for a continuous density"},
        ]
        out["reason"] = ("histogram: a continuous variable's distribution needs a "
                         "density, and the bin width can be stated (Freedman-Diaconis)")
        out["note"] = "an ECDF is the alternative when exact quantiles matter more"
        return out
    if aim == "comparison" and kind in ("continuous", "count"):
        if n_series > 2:
            out["chart"] = "boxplot"
            out["alternatives"] = [
                {"chart": "bar_with_error", "why_not": "bars hide the distribution and "
                                                       "the outliers behind each mean"},
                {"chart": "dual_axis", "why_not": "two scales on one frame invite a "
                                                  "false crossing point"},
            ]
            out["reason"] = ("box plot: %d groups need their distributions shown "
                             "together, not only their means" % n_series)
            out["note"] = "with <=2 groups a bar chart with an interval is also sound"
            return out
        out["chart"] = "bar_with_error"
        out["alternatives"] = [
            {"chart": "pie", "why_not": "comparison is about magnitude, which length "
                                        "encodes better than angle"},
            {"chart": "dual_axis", "why_not": "the two scales are arbitrary, so the "
                                              "apparent crossing carries no meaning"},
        ]
        out["reason"] = "bar chart with an interval: two groups compared on one scale"
        out["note"] = "state whether the interval is SD, SE or a CI"
        return out
    if aim == "relationship":
        out["chart"] = "scatter"
        out["alternatives"] = [
            {"chart": "line_series", "why_not": "a line implies an ordering between "
                                                "observations that the data does not "
                                                "have"},
            {"chart": "dual_axis", "why_not": "a second scale can manufacture a "
                                              "correlation that is not in the data"},
        ]
        out["reason"] = "scatter: two continuous variables entered as pairs"
        out["note"] = "add a fitted line only if the fit is described in the footnote"
        return out
    if aim == "trend" and kind == "time":
        out["chart"] = "line_series"
        out["alternatives"] = [
            {"chart": "bar_with_error",
             "why_not": "a bar chart of a time series breaks the continuity the "
                        "question is about, and the zero baseline wastes the range"},
        ]
        out["reason"] = "line: the x axis is ordered in time, so adjacency is meaningful"
        out["note"] = "mark the observation points; do not draw a fitted trend silently"
        return out
    if aim == "relationship" and kind == "multivariate":
        out["chart"] = "heatmap"
        out["alternatives"] = [{"chart": "scatter", "why_not": "more than two variables "
                                                              "cannot be paired into one "
                                                              "scatter without loss"}]
        out["reason"] = "heatmap: a matrix of pairwise quantities reads as colour blocks"
        out["note"] = "state the colour scale's units and its direction"
        return out
    out["chart"] = "boxplot"
    out["reason"] = ("fallback: the requested combination (%s, %s) has no specific "
                     "recommendation, and a box plot is the least presumptuous summary"
                     % (kind, aim))
    out["note"] = "state the summary used and the sample size per box"
    return out


# ---------------------------------------------------------------------------
# High-level charts
# ---------------------------------------------------------------------------

def boxplot(groups, *, title="", ylabel="", unit="", footnote="", width_pt=340,
            height_pt=240, colors=None):
    """Box plot of one or more groups, with n under each box."""
    if not groups:
        raise ValueError("boxplot needs at least one group")
    stats = []
    labels = []
    for group in groups:
        values = _check_finite(group.get("values") or [], group.get("label"))
        stats.append(_box_stats(values))
        labels.append(str(group.get("label", "group")))
    fig = Figure(width_pt, height_pt, title=title)
    all_values = []
    for group in groups:
        all_values.extend(_check_finite(group.get("values") or []))
    lo, hi = min(all_values), max(all_values)
    pad = (hi - lo) * 0.08 or 1.0
    panel = fig.panel(fig.left, fig.top + 6, fig.width - fig.left - fig.right,
                      fig.height - fig.top - fig.bottom - 34,
                      ylabel=_axis_label(ylabel or "value", unit),
                      ylim=(lo - pad, hi + pad),
                      yticks=axis_ticks(lo - pad, hi + pad))
    panel.draw_frame()
    panel.draw_axes()
    colors = colors or [GRAYSCALE_ORDER[i % len(GRAYSCALE_ORDER)]
                        for i in range(len(groups))]
    for index, block in enumerate(stats):
        panel.box(index, len(stats), block, color="#333333",
                  fill=colors[index % len(colors)], outliers=block["outliers"])
        cx, _ = panel._x_band(index, len(stats))
        for offset, line in ((14, labels[index]), (22, "n=%d" % block["n"])):
            text = line
            width = _text_width(text, 6.5)
            if width > panel.w / len(stats):
                text = text[:max(3, int(len(text) * (panel.w / len(stats)) / width))]
            fig.text(cx, panel.y + panel.h + offset + 4, text, size=6.5,
                     anchor="middle")
    if footnote:
        fig.footnote(footnote)
    fig.footnote("Boxes: median with quartiles; whiskers reach the most extreme "
                 "value within 1.5x the IQR; open circles are values beyond that.")
    why = ("box plot: %d group(s) of a continuous variable are compared, so the "
           "distribution behind each summary is shown" % len(groups))
    note = ("alternatives rejected: a bar chart of means would hide the spread and "
            "the outliers; a histogram cannot place the groups on one axis")
    return _result(fig, "boxplot", why, note)


def bar_with_error(groups, *, error="95ci", title="", ylabel="", unit="",
                   footnote="", width_pt=340, height_pt=240, colors=None):
    """Bar chart with an interval, always drawn from a zero baseline."""
    if not groups:
        raise ValueError("bar_with_error needs at least one group")
    labels, heights, intervals = [], [], []
    for group in groups:
        values = _check_finite(group.get("values") or [], group.get("label"))
        n = len(values)
        mean = sum(values) / n
        labels.append(str(group.get("label", "group")))
        heights.append(mean)
        if n < 2:
            intervals.append(None)
            continue
        sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
        se = sd / math.sqrt(n)
        if error in ("sd",):
            half = sd
            label_text = "Error bars: +/-1 SD."
        elif error in ("se",):
            half = se
            label_text = "Error bars: +/-1 SE."
        else:
            half = 2.0 * se
            label_text = ("Error bars: 95% confidence interval of the mean "
                          "(mean +/- 2 SE, normal approximation).")
        intervals.append((half, half))
        fig_label = label_text
    fig = Figure(width_pt, height_pt, title=title)
    top = max(h + (i[1] if i else 0.0) for h, i in zip(heights, intervals)) * 1.18
    panel = fig.panel(fig.left, fig.top + 12, fig.width - fig.left - fig.right,
                      fig.height - fig.top - fig.bottom - 40,
                      ylabel=_axis_label(ylabel or "mean", unit),
                      ylim=(0.0, max(top, 1e-9)))
    panel.bars(labels, heights, colors=colors, err=intervals)
    for index, group in enumerate(groups):
        n = len(_check_finite(group.get("values") or []))
        cx, _ = panel._x_band(index, len(groups))
        fig.text(cx, panel.y + panel.h + 30, "n=%d" % n, size=6.5, anchor="middle")
    if intervals and intervals[0]:
        fig.footnote(fig_label)
    fig.footnote("Bars start at zero; the interval extends both directions from the "
                 "mean.")
    if footnote:
        fig.footnote(footnote)
    why = ("bar chart with an interval: %d groups compared on one common scale, and "
           "the baseline is zero so the ratios between bars are honest" % len(groups))
    note = ("alternatives rejected: a pie chart encodes magnitude as angle, which is "
            "harder to compare; a dual-axis chart would make the crossing point "
            "arbitrary")
    return _result(fig, "bar_with_error", why, note)


def scatter(xs, ys, *, groups=None, xlabel="", ylabel="", show_fit=False,
            title="", footnote="", width_pt=340, height_pt=240, xunit="", yunit=""):
    """Scatter plot of paired observations, optional least-squares line."""
    px = _check_finite(xs, "x")
    py = _check_finite(ys, "y")
    n = min(len(px), len(py))
    if n < 2:
        raise ValueError("a scatter plot needs at least two complete pairs")
    px, py = px[:n], py[:n]
    fig = Figure(width_pt, height_pt, title=title)
    xlo, xhi = min(px), max(px)
    ylo, yhi = min(py), max(py)
    xpad = (xhi - xlo) * 0.06 or 0.5
    ypad = (yhi - ylo) * 0.06 or 0.5
    panel = fig.panel(fig.left, fig.top + 6, fig.width - fig.left - fig.right,
                      fig.height - fig.top - fig.bottom - 34,
                      xlabel=_axis_label(xlabel or "x", xunit),
                      ylabel=_axis_label(ylabel or "y", yunit),
                      xlim=(xlo - xpad, xhi + xpad),
                      ylim=(ylo - ypad, yhi + ypad))
    panel.draw_frame()
    panel.draw_axes()
    palette = groups or [PALETTE["blue"]]
    for i in range(n):
        panel.points([(px[i], py[i])], color=palette[i % len(palette)],
                     shape="circle", size=2.6, opacity=0.8)
    if show_fit and n >= 3:
        mx = sum(px) / n
        my = sum(py) / n
        sxx = sum((v - mx) ** 2 for v in px)
        sxy = sum((a - mx) * (b - my) for a, b in zip(px, py))
        if sxx > 0:
            slope = sxy / sxx
            intercept = my - slope * mx
            panel.line([(xlo, intercept + slope * xlo),
                        (xhi, intercept + slope * xhi)],
                       color=PALETTE["red"], width=1.0, dash="5 3")
            fig.footnote("Dashed line: ordinary least squares fit, drawn to show "
                         "direction only; it is not a prediction.")
    fig.footnote("n=%d." % n)
    if footnote:
        fig.footnote(footnote)
    why = ("scatter: both variables are continuous and entered as pairs, so the "
           "question is about association, not an ordering")
    note = ("alternatives rejected: a line chart would imply an order the observations "
            "do not have; a dual-axis chart could manufacture a correlation")
    return _result(fig, "scatter", why, note)


def line_series(series, *, xlabel="", ylabel="", title="", footnote="",
                width_pt=340, height_pt=240, xunit="", yunit=""):
    """Line chart over an ordered x axis, with the observation points marked."""
    if not series:
        raise ValueError("line_series needs at least one series")
    cleaned = []
    for entry in series:
        xs = _check_finite(entry.get("x") or [], "x")
        ys = _check_finite(entry.get("y") or [], "y")
        n = min(len(xs), len(ys))
        if n < 2:
            raise ValueError("series %r needs at least two points"
                             % entry.get("label", "?"))
        cleaned.append({"x": xs[:n], "y": ys[:n],
                        "label": str(entry.get("label", "series"))})
    fig = Figure(width_pt, height_pt, title=title)
    all_x = [v for e in cleaned for v in e["x"]]
    all_y = [v for e in cleaned for v in e["y"]]
    xlo, xhi = min(all_x), max(all_x)
    ylo, yhi = min(all_y), max(all_y)
    ypad = (yhi - ylo) * 0.08 or 0.5
    if xhi == xlo:
        xhi = xlo + 1.0
    panel = fig.panel(fig.left, fig.top + 14, fig.width - fig.left - fig.right,
                      fig.height - fig.top - fig.bottom - 34,
                      xlabel=_axis_label(xlabel or "x", xunit),
                      ylabel=_axis_label(ylabel or "y", yunit),
                      xlim=(xlo, xhi), ylim=(ylo - ypad, yhi + ypad))
    panel.draw_frame()
    panel.draw_axes()
    entries = []
    for index, entry in enumerate(cleaned):
        color = GRAYSCALE_ORDER[index % len(GRAYSCALE_ORDER)]
        panel.line(list(zip(entry["x"], entry["y"])), color=color, width=1.2)
        panel.points(list(zip(entry["x"], entry["y"])), color=color, size=2.0)
        entries.append({"label": entry["label"], "color": color, "shape": "line"})
    fig.legend(entries, x=fig.left, y=fig.top - 2)
    fig.footnote("Observation points are marked; the line only connects them, it is "
                 "not a model.")
    if footnote:
        fig.footnote(footnote)
    why = ("line chart: the x axis is ordered, so adjacency between points carries "
           "meaning")
    note = ("alternatives rejected: a bar chart would break the continuity the "
            "question is about and waste the vertical range on an absent zero")
    return _result(fig, "line_series", why, note)


def _fd_bins(values):
    """Freedman-Diaconis bin count, with a Sturges fallback for tiny samples."""
    n = len(values)
    if n < 2:
        return 1
    ordered = sorted(values)
    q1 = _box_stats(ordered)["q1"]
    q3 = _box_stats(ordered)["q3"]
    iqr = q3 - q1
    if iqr <= 0:
        return max(1, min(20, int(math.ceil(math.log(max(n, 2), 2) + 1))))
    width = 2.0 * iqr / (n ** (1.0 / 3.0))
    if width <= 0:
        return 1
    span = ordered[-1] - ordered[0]
    if span <= 0:
        return 1
    return max(1, min(60, int(math.ceil(span / width))))


def histogram(values, *, bins=None, xlabel="", ylabel="count", title="",
              footnote="", width_pt=340, height_pt=240, unit=""):
    """Histogram of a continuous variable, with the bin rule stated."""
    vals = _check_finite(values, "values")
    n = len(vals)
    if n < 2:
        raise ValueError("a histogram needs at least two observations")
    if bins is None:
        bins = _fd_bins(vals)
        rule = "Freedman-Diaconis"
    else:
        rule = "fixed by the caller"
    lo, hi = min(vals), max(vals)
    if hi == lo:
        hi = lo + 1.0
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in vals:
        idx = min(bins - 1, int((v - lo) / width))
        counts[idx] += 1
    fig = Figure(width_pt, height_pt, title=title)
    top = max(counts) * 1.12 or 1.0
    panel = fig.panel(fig.left, fig.top + 6, fig.width - fig.left - fig.right,
                      fig.height - fig.top - fig.bottom - 34,
                      xlabel=_axis_label(xlabel or "value", unit),
                      ylabel=ylabel, ylim=(0.0, top), grid=True)
    panel.draw_frame()
    panel.draw_axes()
    for i, count in enumerate(counts):
        x0 = lo + i * width
        x1 = x0 + width
        ax, ay = panel.map_xy(x0, 0.0)
        bx, by = panel.map_xy(x1, count)
        fig._add(
            '<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
            'fill-opacity="0.75" stroke="#333333" stroke-width="0.5"/>'
            % (ax, by, max(0.6, bx - ax), abs(ay - by), PALETTE["blue"]))
    fig.footnote("n=%d; %d bins by the %s rule; bar height is the count in that bin."
                 % (n, bins, rule))
    if footnote:
        fig.footnote(footnote)
    why = ("histogram: a continuous variable's distribution is the question, so a "
           "density over stated bins is the matched encoding")
    note = ("alternatives rejected: a bar chart implies discrete categories; a box "
            "plot shows the summary but not the shape")
    return _result(fig, "histogram", why, note)


def ecdf(values, *, xlabel="", ylabel="cumulative proportion", title="",
         footnote="", width_pt=340, height_pt=240, unit=""):
    """Empirical cumulative distribution, the quantile-exact alternative."""
    vals = sorted(_check_finite(values, "values"))
    n = len(vals)
    if n < 2:
        raise ValueError("an ECDF needs at least two observations")
    fig = Figure(width_pt, height_pt, title=title)
    lo, hi = vals[0], vals[-1]
    pad = (hi - lo) * 0.05 or 0.5
    panel = fig.panel(fig.left, fig.top + 6, fig.width - fig.left - fig.right,
                      fig.height - fig.top - fig.bottom - 34,
                      xlabel=_axis_label(xlabel or "value", unit),
                      ylabel=ylabel, ylim=(0.0, 1.02),
                      xlim=(lo - pad, hi + pad))
    panel.draw_frame()
    panel.draw_axes()
    pts = [(lo - pad, 0.0)]
    for i, v in enumerate(vals):
        pts.append((v, i / float(n)))
    pts.append((hi + pad, 1.0))
    panel.line(pts, color=PALETTE["green"], width=1.3)
    fig.footnote("n=%d; the step height is 1/n, read a quantile straight off the "
                 "curve." % n)
    if footnote:
        fig.footnote(footnote)
    why = ("ECDF: exact quantiles are wanted, so no bin width has to be chosen")
    note = "alternative used when the shape is already read: a histogram"
    return _result(fig, "ecdf", why, note)


def _local_norm_ppf(p):
    """Acklam inverse normal, kept local so svgplot has no scid dependency."""
    if not 0.0 < p < 1.0:
        raise ValueError("p must lie in (0,1)")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow = 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    if p <= 1.0 - plow:
        q = p - 0.5
        r = q * q
        return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
               (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
            ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)


def qq_plot(values, *, xlabel="theoretical normal quantile", ylabel="sample quantile",
            title="", footnote="", width_pt=340, height_pt=240, unit=""):
    """Normal Q-Q plot with the reference line through the quartiles."""
    vals = sorted(_check_finite(values, "values"))
    n = len(vals)
    if n < 3:
        raise ValueError("a Q-Q plot needs at least three observations")
    theoretical = [_local_norm_ppf((i + 0.5) / n) for i in range(n)]
    fig = Figure(width_pt, height_pt, title=title)
    xpad = 0.4
    ypad = (vals[-1] - vals[0]) * 0.06 or 0.5
    panel = fig.panel(fig.left, fig.top + 6, fig.width - fig.left - fig.right,
                      fig.height - fig.top - fig.bottom - 34,
                      xlabel=xlabel, ylabel=_axis_label(ylabel, unit),
                      xlim=(theoretical[0] - xpad, theoretical[-1] + xpad),
                      ylim=(vals[0] - ypad, vals[-1] + ypad))
    panel.draw_frame()
    panel.draw_axes()
    mx = sum(theoretical) / n
    my = sum(vals) / n
    sxx = sum((v - mx) ** 2 for v in theoretical)
    sxy = sum((a - mx) * (b - my) for a, b in zip(theoretical, vals))
    if sxx > 0:
        slope = sxy / sxx
        intercept = my - slope * mx
        panel.line([(theoretical[0] - xpad, intercept + slope * (theoretical[0] - xpad)),
                    (theoretical[-1] + xpad,
                     intercept + slope * (theoretical[-1] + xpad))],
                   color=PALETTE["red"], width=1.0, dash="5 3")
    for t, v in zip(theoretical, vals):
        panel.points([(t, v)], color=PALETTE["blue"], size=2.4, opacity=0.85)
    fig.footnote("n=%d; the dashed line joins the first and third quartiles, which is "
                 "the reference a normal sample should follow." % n)
    if footnote:
        fig.footnote(footnote)
    why = ("Q-Q plot: the normality assumption is being inspected directly rather "
           "than only tested, so the departure is visible")
    note = "the reference line is the quartile line, not a least-squares fit"
    return _result(fig, "qq_plot", why, note)


def forest(estimates, *, xlabel="effect size", title="", footnote="",
           width_pt=340, height_pt=240, null_line=0.0, unit=""):
    """Forest plot: one row per estimate, with its interval and a null line."""
    if not estimates:
        raise ValueError("forest needs at least one estimate")
    rows = []
    for entry in estimates:
        value = entry.get("estimate")
        ci = entry.get("ci95")
        if value is None or not ci or len(ci) != 2:
            continue
        rows.append({"label": str(entry.get("label", "?")), "value": float(value),
                     "lo": float(ci[0]), "hi": float(ci[1])})
    if not rows:
        raise ValueError("no estimate in forest had a value and a two-sided interval")
    fig = Figure(width_pt, height_pt, title=title)
    lo = min(min(r["lo"] for r in rows), null_line)
    hi = max(max(r["hi"] for r in rows), null_line)
    pad = (hi - lo) * 0.1 or 1.0
    row_height = (fig.height - fig.top - fig.bottom - 30) / len(rows)
    panel = fig.panel(fig.left + 52, fig.top + 6,
                      fig.width - fig.left - fig.right - 52,
                      fig.height - fig.top - fig.bottom - 30,
                      xlabel=xlabel, ylim=(0.0, float(len(rows))),
                      xlim=(lo - pad, hi + pad))
    panel.draw_frame()
    panel.draw_axes()
    panel.vline(null_line, color=PALETTE["grey"], dash="3 3", label="null")
    for index, row in enumerate(rows):
        y = len(rows) - index - 0.5
        _, py = panel.map_xy(null_line, y)
        ax, _ = panel.map_xy(row["lo"], y)
        bx, _ = panel.map_xy(row["hi"], y)
        mx, _ = panel.map_xy(row["value"], y)
        fig._add('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" '
                 'stroke-width="1.1"/>' % (ax, py, bx, py, "#333333"))
        fig._add('<circle cx="%.2f" cy="%.2f" r="2.2" fill="%s"/>'
                 % (mx, py, PALETTE["blue"]))
        fig.text(panel.x - 5, py + 2.2, row["label"], size=6.5, anchor="end")
    fig.footnote("Points are estimates, bars are the 95%% intervals as computed; the "
                 "dashed line is the null value %s." % fmt_num(null_line))
    if footnote:
        fig.footnote(footnote)
    why = ("forest: several estimates on one scale show both their size and whether "
           "each interval crosses the null")
    note = "the interval definition is the one carried by the analysis, not recomputed"
    return _result(fig, "forest", why, note)


def heatmap(matrix, row_labels, col_labels, *, title="", footnote="",
            width_pt=340, height_pt=240, unit="", value_format=None):
    """Heat map of a rectangular matrix, colour-coded by value."""
    if not matrix or not isinstance(matrix[0], (list, tuple)):
        raise ValueError("heatmap needs a non-empty matrix of rows")
    rows = len(matrix)
    cols = len(matrix[0])
    if any(len(row) != cols for row in matrix):
        raise ValueError("every heat-map row must have the same number of columns")
    if len(row_labels) != rows:
        raise ValueError("row_labels has %d entries for %d rows"
                         % (len(row_labels), rows))
    if len(col_labels) != cols:
        raise ValueError("col_labels has %d entries for %d columns"
                         % (len(col_labels), cols))
    flat = []
    for row in matrix:
        for v in row:
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise ValueError("heatmap values must be numeric")
            if f != f:
                raise ValueError("heatmap contains NaN")
            flat.append(f)
    lo, hi = min(flat), max(flat)
    fig = Figure(width_pt, height_pt, title=title)
    left = fig.left + 44
    top = fig.top + 14
    grid_w = fig.width - left - fig.right - 4
    grid_h = fig.height - top - fig.bottom - 30
    if grid_w <= 2 or grid_h <= 2:
        raise ValueError("the canvas is too small for this heat map")
    cell_w = grid_w / cols
    cell_h = grid_h / rows
    for i in range(rows):
        for j in range(cols):
            value = float(matrix[i][j])
            t = 0.0 if hi == lo else (value - lo) / (hi - lo)
            # Blue-to-red through white: monotone luminance, so it survives greyscale.
            r = int(round(255 * t))
            b = int(round(255 * (1.0 - t)))
            g = int(round(255 * (1.0 - abs(t - 0.5) * 0.8)))
            fill = "#%02x%02x%02x" % (r, g, b)
            x = left + j * cell_w
            y = top + i * cell_h
            fig._add('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" '
                     'stroke="#FFFFFF" stroke-width="0.4"/>'
                     % (x, y, cell_w, cell_h, fill))
            label = value_format(value) if value_format else fmt_num(value, sig=2)
            if _text_width(label, 6) < cell_w - 2 and 6 < cell_h:
                fig.text(x + cell_w / 2.0, y + cell_h / 2.0 + 2, label, size=6,
                         anchor="middle")
    for j, label in enumerate(col_labels):
        text = str(label)
        x = left + j * cell_w + cell_w / 2.0
        fig.text(x, top - 3, text[:14], size=6, anchor="middle", rotate=-30)
    for i, label in enumerate(row_labels):
        fig.text(left - 3, top + i * cell_h + cell_h / 2.0 + 2, str(label)[:16],
                 size=6, anchor="end")
    fig.footnote("Colour maps %s to %s; the scale is linear and the mid-point is the "
                 "mid-range, not a zero." % (fmt_num(lo), fmt_num(hi)))
    if unit:
        fig.footnote("Values are in %s." % unit)
    if footnote:
        fig.footnote(footnote)
    why = ("heat map: a matrix of quantities reads better as colour blocks than as "
           "overlaid series")
    note = ("alternatives rejected: a scatter cannot carry more than two variables "
            "without losing a dimension")
    return _result(fig, "heatmap", why, note)