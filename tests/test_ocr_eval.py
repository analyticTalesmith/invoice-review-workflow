"""Field-region OCR scoring used by the milestone-2 OCR bake-off."""

import pytest

from invoice_processing.extraction import OcrLine
from invoice_processing.ocr_eval import (
    FieldScore,
    reference_texts,
    region_text,
    score_page,
    substring_cer,
    summarize,
)


def line(text: str, bbox: tuple[int, int, int, int]) -> OcrLine:
    return OcrLine(text=text, page=1, bbox=bbox, confidence=0.9)


def test_substring_cer_ignores_surrounding_label_text() -> None:
    assert substring_cer("$1,234.56", "Total due $1,234.56") == 0.0


def test_substring_cer_counts_character_errors_against_the_reference() -> None:
    assert substring_cer("1,234.56", "Total 1,284.56") == pytest.approx(1 / 8)
    assert substring_cer("ABC", "") == 1.0


def test_substring_cer_ignores_whitespace() -> None:
    assert substring_cer("Net 30 days", "Net30days") == 0.0


def test_region_text_joins_overlapping_lines_left_to_right_and_skips_others() -> None:
    lines = [
        line("234.56", (330, 100, 380, 120)),
        line("$1,", (300, 102, 328, 122)),
        line("Total", (200, 102, 260, 122)),
        line("Thank you", (200, 300, 300, 320)),
    ]
    assert region_text(lines, (290, 98, 390, 124)) == "$1, 234.56"


def test_region_text_needs_real_vertical_overlap() -> None:
    lines = [line("next row", (100, 118, 200, 140))]
    assert region_text(lines, (100, 100, 200, 120)) == ""


def test_reference_texts_follow_document_order_and_skip_empty_fields() -> None:
    html = (
        '<p data-field="vendor_name">Acme <b>Supply</b></p>'
        '<span data-field="total_cents"></span>'
        '<tr data-field="line_items"><td>Pens</td><td>2</td></tr>'
        '<tr data-field="line_items"><td>Ink</td><td>1</td></tr>'
    )
    assert reference_texts(html) == {
        "vendor_name": ["Acme Supply"],
        "line_items": ["Pens 2", "Ink 1"],
    }


def test_score_page_scores_every_reference_region() -> None:
    html = '<p data-field="vendor_name">Acme</p><p data-field="total_cents">$9.00</p>'
    regions = {
        "vendor_name": {"page": 1, "bbox": [0, 0, 100, 20]},
        "total_cents": {"page": 1, "bbox": [0, 50, 100, 70]},
    }
    lines = [line("Acme", (0, 0, 60, 20)), line("Total $9.08", (0, 50, 100, 70))]
    scores = score_page(html, regions, lines)
    assert scores == [
        FieldScore("vendor_name", "Acme", "Acme", 0.0),
        FieldScore("total_cents", "$9.00", "Total $9.08", 1 / 5),
    ]


def test_summarize_reports_mean_cer_and_exact_rate() -> None:
    scores = [
        FieldScore("total_cents", "a", "a", 0.0),
        FieldScore("total_cents", "b", "x", 1.0),
        FieldScore("vendor_name", "c", "c", 0.0),
    ]
    assert summarize(scores) == {"fields": 3, "mean_cer": pytest.approx(1 / 3), "exact": 2 / 3}


def test_region_text_excludes_a_neighbouring_row_whose_center_lies_outside() -> None:
    # Dense tables: the next row's box overlaps most of this row's height.
    lines = [line("this row", (0, 100, 90, 118)), line("next row", (0, 106, 90, 128))]
    assert region_text(lines, (0, 98, 100, 116)) == "this row"


def test_region_text_uses_a_rotated_quad_to_keep_out_neighbouring_rows() -> None:
    # A row tilted 2 degrees: its left end sits 40 px lower than its right end.
    quad = [(0.0, 140.0), (1150.0, 100.0), (1151.0, 130.0), (1.0, 170.0)]
    lines = [
        line("Desk lamp", (10, 138, 200, 166)),
        line("$42.00", (1050, 100, 1140, 128)),
        line("next row", (1050, 132, 1140, 160)),  # inside the bbox, below the quad
        line("previous row", (10, 106, 200, 134)),  # inside the bbox, above the quad
    ]
    assert region_text(lines, quad) == "Desk lamp $42.00"
