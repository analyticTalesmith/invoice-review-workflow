"""Draw the milestone 5 charts as standalone SVG from ``summary.json``.

    uv run python spikes/calibration-eval/charts.py <summary.json> <output_dir>

- ``heatmap.svg``: two 3 x 3 grids (clarity x scan) on one sequential blue ramp and one
  fixed domain, 70% to 100%: key fields read right, and invoices handled right.
- ``reliability.svg``: predicted confidence against observed accuracy, per field and per
  invoice, with the diagonal as perfect calibration.

Each mark has a native tooltip (``<title>``); the evidence page carries the same numbers
as tables. Colors follow the dataviz reference palette (validated light and dark).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

CLARITIES = ("clean", "typical", "muddled")
SCANS = ("none", "light", "heavy")
RAMP = (  # sequential blue, steps 100 -> 700
    "#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
    "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e",
)  # fmt: skip
DOMAIN = (0.70, 1.00)
STYLE = """<style>
  .surface { fill: #ffffff; } .ink { fill: #191919; } .ink2 { fill: #666666; }
  .rule { stroke: #d9d9d9; } .s1 { fill: #257de0; } .s2 { fill: #f47230; }
  .on-dark { fill: #ffffff; } text { font-family: system-ui, -apple-system, sans-serif; }
  @media (prefers-color-scheme: dark) {
    .surface { fill: #191919; } .ink { fill: #efefef; } .ink2 { fill: #9c9c9c; }
    .rule { stroke: #383838; } .s1 { fill: #338ced; } .s2 { fill: #e76624; }
  }
</style>"""


def _step(value: float) -> int:
    low, high = DOMAIN
    share = min(1.0, max(0.0, (value - low) / (high - low)))
    return round(share * (len(RAMP) - 1))


def heatmap(summary: dict[str, Any]) -> str:
    cell, gap, left, top = 92, 2, 96, 64
    panels = (
        ("Key fields read right", "fields_correct", "fields", "fields"),
        ("Invoices handled right", "handled_right", "pages", "invoices"),
    )
    width = left + 2 * (3 * (cell + gap)) + 80
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 420" '
        f'role="img" aria-label="Accuracy by clarity and scan quality">',
        STYLE,
        f'<rect class="surface" width="{width}" height="420"/>',
    ]
    for index, (title, numerator, denominator, noun) in enumerate(panels):
        x0 = left + index * (3 * (cell + gap) + 64)
        out.append(
            f'<text class="ink" x="{x0}" y="28" font-size="15" font-weight="600">{title}</text>'
        )
        for col, scan in enumerate(SCANS):
            out.append(
                f'<text class="ink2" x="{x0 + col * (cell + gap) + cell / 2}" y="{top - 10}" '
                f'font-size="12" text-anchor="middle">scan: {scan}</text>'
            )
        for row, clarity in enumerate(CLARITIES):
            y = top + row * (cell + gap)
            if index == 0:
                out.append(
                    f'<text class="ink2" x="{left - 10}" y="{y + cell / 2 + 4}" font-size="12" '
                    f'text-anchor="end">{clarity}</text>'
                )
            for col, scan in enumerate(SCANS):
                c = summary["heatmap"][clarity][scan]
                share = c[numerator] / c[denominator]
                step = _step(share)
                x = x0 + col * (cell + gap)
                ink = "on-dark" if step >= 7 else "ink"
                tip = (
                    f"{clarity} / scan {scan}: {share:.1%} "
                    f"({c[numerator]} of {c[denominator]} {noun})"
                )
                out.append(
                    f"<g><title>{escape(tip)}</title>"
                    f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="4" '
                    f'fill="{RAMP[step]}"/>'
                    f'<text class="{ink}" x="{x + cell / 2}" y="{y + cell / 2 + 5}" '
                    f'font-size="15" text-anchor="middle">{share:.1%}</text></g>'
                )
    # Legend: the ramp over the fixed domain.
    lx, ly, lw = left, top + 3 * (cell + gap) + 30, 3 * (cell + gap)
    for n, color in enumerate(RAMP):
        out.append(
            f'<rect x="{lx + n * lw / len(RAMP)}" y="{ly}" width="{lw / len(RAMP) - 1}" '
            f'height="10" fill="{color}"/>'
        )
    out.append(f'<text class="ink2" x="{lx}" y="{ly + 26}" font-size="12">70% or less</text>')
    out.append(
        f'<text class="ink2" x="{lx + lw}" y="{ly + 26}" font-size="12" '
        f'text-anchor="end">100%</text>'
    )
    out.append(
        f'<text class="ink2" x="{lx}" y="{ly + 48}" font-size="12">Test split + held-out '
        f"templates, 456 pages. Handled right: an erroneous invoice not accepted, a correct "
        f"one accepted.</text>"
    )
    out.append("</svg>")
    return "\n".join(out)


def reliability_chart(summary: dict[str, Any]) -> str:
    size, left, top = 360, 64, 40
    width, height = left + size + 190, top + size + 60

    def xy(predicted: float, observed: float) -> tuple[float, float]:
        return left + predicted * size, top + (1 - observed) * size

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="Calibration: predicted against observed accuracy">',
        STYLE,
        f'<rect class="surface" width="{width}" height="{height}"/>',
        f'<text class="ink" x="{left}" y="24" font-size="15" font-weight="600">'
        f"Predicted confidence against observed accuracy</text>",
    ]
    for tick in (0, 0.25, 0.5, 0.75, 1.0):
        x, y = xy(tick, tick)
        out.append(
            f'<line class="rule" x1="{left}" x2="{left + size}" y1="{y}" y2="{y}" '
            f'stroke-width="1"/>'
        )
        out.append(
            f'<text class="ink2" x="{left - 8}" y="{y + 4}" font-size="11" '
            f'text-anchor="end">{tick:.0%}</text>'
        )
        out.append(
            f'<text class="ink2" x="{x}" y="{top + size + 18}" font-size="11" '
            f'text-anchor="middle">{tick:.0%}</text>'
        )
    x1, y1 = xy(0, 0)
    x2, y2 = xy(1, 1)
    out.append(
        f'<line class="rule" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke-width="2" '
        f'stroke-dasharray="4 4"/>'
    )
    lx_, ly_ = xy(0.6, 0.6)
    out.append(
        f'<text class="ink2" x="{lx_ + 8}" y="{ly_ + 18}" font-size="11">perfect calibration</text>'
    )
    out.append(
        f'<text class="ink2" x="{left + size / 2}" y="{top + size + 40}" font-size="12" '
        f'text-anchor="middle">predicted confidence</text>'
    )
    out.append(
        f'<text class="ink2" x="16" y="{top + size / 2}" font-size="12" text-anchor="middle" '
        f'transform="rotate(-90 16 {top + size / 2})">observed accuracy</text>'
    )
    series = (
        ("field_reliability", "s1", "circle", "per key field", "fields"),
        ("page_reliability", "s2", "square", "per invoice", "invoices"),
    )
    for key, css, shape, label, noun in series:
        for b in summary[key]:
            x, y = xy(b["mean_predicted"], b["observed"])
            tip = (
                f"{label}: predicted {b['mean_predicted']:.1%}, observed {b['observed']:.1%} "
                f"({b['count']} {noun})"
            )
            mark = (
                f'<circle class="{css}" cx="{x}" cy="{y}" r="6" stroke="#ffffff" stroke-width="2"/>'
                if shape == "circle"
                else f'<rect class="{css}" x="{x - 6}" y="{y - 6}" width="12" height="12" '
                f'rx="2" stroke="#ffffff" stroke-width="2"/>'
            )
            out.append(f"<g><title>{escape(tip)}</title>{mark}</g>")
    # Legend with direct names; identity is never color alone (shape differs too).
    lx = left + size + 24
    out.append(f'<circle class="s1" cx="{lx + 6}" cy="{top + 16}" r="6"/>')
    out.append(
        f'<text class="ink" x="{lx + 18}" y="{top + 20}" font-size="12">per key field</text>'
    )
    out.append(f'<text class="ink2" x="{lx + 18}" y="{top + 36}" font-size="11">'
               f"ECE {summary['field_ece']:.3f}</text>")  # fmt: skip
    out.append(f'<rect class="s2" x="{lx}" y="{top + 54}" width="12" height="12" rx="2"/>')
    out.append(f'<text class="ink" x="{lx + 18}" y="{top + 64}" font-size="12">per invoice</text>')
    out.append(f'<text class="ink2" x="{lx + 18}" y="{top + 80}" font-size="11">'
               f"ECE {summary['page_ece']:.3f}</text>")  # fmt: skip
    out.append(
        f'<text class="ink2" x="{lx}" y="{top + 112}" font-size="11">'
        "Fitted on 134 dev pages;</text>"
    )
    out.append(
        f'<text class="ink2" x="{lx}" y="{top + 128}" font-size="11">measured on 456 report'
        f" pages.</text>"
    )
    out.append("</svg>")
    return "\n".join(out)


def main(summary_path: str, output_dir: str) -> None:
    summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "heatmap.svg").write_text(heatmap(summary), encoding="utf-8")
    (output / "reliability.svg").write_text(reliability_chart(summary), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
