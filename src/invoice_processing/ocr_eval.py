"""Score OCR output against the generator's printed field regions.

Each ground-truth region carries the text the page printed there. An engine is scored on
the text it read inside that region: the character error rate of the printed value against
the best-matching span of the OCR text, so a label read on the same line is not an error.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, cast

from invoice_processing.extraction import OcrLine

Bbox = tuple[float, float, float, float]
Quad = list[tuple[float, float]]

_VOID_TAGS = frozenset(("area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "wbr"))


@dataclass(frozen=True)
class FieldScore:
    field: str
    reference: str
    ocr_text: str
    cer: float


def substring_cer(reference: str, hypothesis: str) -> float:
    """Edit distance from the reference to its best-matching span of the hypothesis,
    divided by the reference length. Whitespace is ignored on both sides."""
    ref = "".join(reference.split())
    hyp = "".join(hypothesis.split())
    if not ref:
        return 0.0
    # Semi-global alignment: the match may start and end anywhere in the hypothesis.
    previous = [0] * (len(hyp) + 1)
    for i, ref_char in enumerate(ref, start=1):
        current = [i] + [0] * len(hyp)
        for j, hyp_char in enumerate(hyp, start=1):
            current[j] = min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (ref_char != hyp_char),
            )
        previous = current
    return min(previous) / len(ref)


def _as_quad(region: Bbox | Quad) -> Quad:
    if len(region) == 4 and isinstance(region[0], (int, float)):
        x0, y0, x1, y1 = cast(Bbox, region)
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return list(cast(Quad, region))


class _Frame:
    """Coordinates along a region's own text direction: u along its rows, v down them."""

    def __init__(self, quad: Quad) -> None:
        (self.ox, self.oy), (trx, try_), _, (blx, bly) = quad[0], quad[1], quad[2], quad[3]
        self.width = math.dist((self.ox, self.oy), (trx, try_))
        self.height = math.dist((self.ox, self.oy), (blx, bly))
        self.ux, self.uy = (trx - self.ox) / self.width, (try_ - self.oy) / self.width
        self.vx, self.vy = (blx - self.ox) / self.height, (bly - self.oy) / self.height

    def uv(self, x: float, y: float) -> tuple[float, float]:
        dx, dy = x - self.ox, y - self.oy
        return dx * self.ux + dy * self.uy, dx * self.vx + dy * self.vy

    def contains(self, box: tuple[int, int, int, int]) -> bool:
        """The line overlaps the region along its rows and its center lies within its rows.

        In dense tables a neighbouring row's box can cover most of a row, so the center
        decides membership; on rotated scans the region's own frame keeps rows apart.
        """
        x0, y0, x1, y1 = box
        us = [self.uv(x, y)[0] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        _, v = self.uv((x0 + x1) / 2, (y0 + y1) / 2)
        return max(us) > 0 and min(us) < self.width and 0 <= v <= self.height


def region_text(lines: Sequence[OcrLine], region: Bbox | Quad) -> str:
    """Text of the OCR lines inside a region (a bbox, or a rotated quad), in reading order."""
    frame = _Frame(_as_quad(region))

    def center_uv(line: OcrLine) -> tuple[float, float]:
        x0, y0, x1, y1 = line.bbox
        return frame.uv((x0 + x1) / 2, (y0 + y1) / 2)

    hits = sorted(
        (line for line in lines if frame.contains(line.bbox)), key=lambda hit: center_uv(hit)[1]
    )
    rows: list[list[OcrLine]] = []
    for line in hits:
        if rows:
            last = rows[-1][-1]
            if abs(center_uv(line)[1] - center_uv(last)[1]) < (last.bbox[3] - last.bbox[1]) / 2:
                rows[-1].append(line)
                continue
        rows.append([line])
    return " ".join(
        line.text for row in rows for line in sorted(row, key=lambda hit: center_uv(hit)[0])
    )


class _FieldTextParser(HTMLParser):
    """Collect the text inside each ``data-field`` element, nested fields included."""

    def __init__(self) -> None:
        super().__init__()
        self.texts: dict[str, list[str]] = {}
        # One entry per open element: its tag, and the field slot it fills, if any.
        self._open: list[tuple[str, tuple[str, int] | None, list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _VOID_TAGS:
            self._add(" ")
            return
        field = dict(attrs).get("data-field")
        slot = None
        if field:
            self.texts.setdefault(field, []).append("")
            slot = (field, len(self.texts[field]) - 1)
        self._open.append((tag, slot, []))

    def handle_endtag(self, tag: str) -> None:
        while self._open:
            open_tag, slot, parts = self._open.pop()
            if slot is not None:
                self.texts[slot[0]][slot[1]] = " ".join("".join(parts).split())
            if open_tag == tag:
                break
        self._add(" ")

    def handle_data(self, data: str) -> None:
        self._add(data)

    def _add(self, text: str) -> None:
        for _, slot, parts in self._open:
            if slot is not None:
                parts.append(text)


def reference_texts(html: str) -> dict[str, list[str]]:
    """Printed text of every non-empty ``data-field`` element, by field, in document order."""
    parser = _FieldTextParser()
    parser.feed(html)
    parser.close()
    return {
        field: [text for text in texts if text]
        for field, texts in parser.texts.items()
        if any(texts)
    }


def score_page(
    html: str, field_regions: Mapping[str, Any], lines: Sequence[OcrLine]
) -> list[FieldScore]:
    """Score every printed field region on one page."""
    scores: list[FieldScore] = []
    for field, references in reference_texts(html).items():
        regions = field_regions.get(field)
        if regions is None:
            continue
        boxes = cast(list[dict[str, Any]], regions if isinstance(regions, list) else [regions])
        for reference, region in zip(references, boxes, strict=False):
            if "quad" in region:
                area: Bbox | Quad = [(float(x), float(y)) for x, y in region["quad"]]
            else:
                x0, y0, x1, y1 = region["bbox"]
                area = (x0, y0, x1, y1)
            text = region_text(lines, area)
            scores.append(FieldScore(field, reference, text, substring_cer(reference, text)))
    return scores


def summarize(scores: Sequence[FieldScore]) -> dict[str, float]:
    """Field count, mean character error rate and exact-read rate."""
    count = len(scores)
    return {
        "fields": count,
        "mean_cer": sum(score.cer for score in scores) / count if count else 0.0,
        "exact": sum(score.cer == 0 for score in scores) / count if count else 0.0,
    }
