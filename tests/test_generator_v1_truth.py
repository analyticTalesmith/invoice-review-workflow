"""Fast checks on generator v1 ground truth and scan geometry (no browser needed)."""

import math
from collections import Counter

from PIL import Image, ImageDraw

from invoice_processing.checks import arithmetic_failures
from invoice_processing.generator_v1 import (
    TEMPLATE_CATALOG,
    apply_scan,
    build_v1_batch,
    quad_bbox,
    scan_rotation,
)


def test_truth_revalidates_exactly_the_injected_check() -> None:
    for invoice in build_v1_batch(seed=304):
        failures = arithmetic_failures(invoice["printed_fields"])
        expected = [error["detail"] for error in invoice["injected_errors"]]
        assert failures == expected, invoice["id"]
        assert arithmetic_failures(invoice["fields"]) == []


def test_every_arithmetic_error_type_appears_in_every_cell() -> None:
    details = Counter(
        (invoice["clarity"], invoice["scan"], error["detail"])
        for invoice in build_v1_batch(seed=304)
        for error in invoice["injected_errors"]
    )
    for clarity in ("clean", "typical", "muddled"):
        for scan in ("none", "light", "heavy"):
            for detail in (
                "line_amount_mismatch",
                "line_sum_mismatch",
                "tax_mismatch",
                "total_mismatch",
            ):
                assert details[(clarity, scan, detail)] == 1


def test_half_of_correct_invoices_are_tricky_but_correct() -> None:
    cases = Counter(invoice["case_type"] for invoice in build_v1_batch(seed=304))
    assert cases["correct"] == cases["tricky_correct"] == 27
    assert cases["error"] == 36


def test_truth_uses_integer_cents_and_spec_fields() -> None:
    for invoice in build_v1_batch(seed=304):
        fields = invoice["printed_fields"]
        assert fields["currency"] == "USD"
        assert 1 <= len(fields["line_items"]) <= 25
        for key in ("subtotal_cents", "shipping_cents", "discount_cents", "total_cents"):
            assert isinstance(fields[key], int)
        for line in fields["line_items"]:
            assert isinstance(line["unit_price_cents"], int)
            assert isinstance(line["amount_cents"], int)
        assert fields["issue_date"] < fields["due_date"]
        assert invoice["sequence"]["related_invoice_id"] is None


def test_same_seed_builds_identical_truth_and_other_seed_differs() -> None:
    assert build_v1_batch(seed=304) == build_v1_batch(seed=304)
    assert build_v1_batch(seed=304) != build_v1_batch(seed=305)


def test_held_out_templates_are_distinct_layouts_from_dev_templates() -> None:
    dev_layouts = {t.layout for t in TEMPLATE_CATALOG if t.split == "dev"}
    held_out_layouts = {t.layout for t in TEMPLATE_CATALOG if t.split == "heldout_template"}
    assert dev_layouts.isdisjoint(held_out_layouts)


def _dark_bbox(image: Image.Image) -> tuple[int, int, int, int]:
    mask = image.convert("L").point([255 if value < 70 else 0 for value in range(256)])
    box = mask.getbbox()
    assert box is not None
    return box


def test_scan_transform_maps_regions_onto_the_transformed_page() -> None:
    page = Image.new("RGB", (1275, 1650), "white")
    target = (400.0, 600.0, 800.0, 700.0)
    ImageDraw.Draw(page).rectangle(target, fill="black")
    unscanned, (quad,), angle = apply_scan(page, [target], "none", seed=1)
    assert unscanned is page and angle == 0.0
    assert quad_bbox(quad) == target
    for scan in ("light", "heavy"):
        scanned, (quad,), angle = apply_scan(page, [target], scan, seed=1)
        assert scanned.size[0] >= page.size[0]
        assert angle != 0.0
        dark = _dark_bbox(scanned)
        x0, y0, x1, y1 = quad_bbox(quad)
        assert 0 <= x0 < x1 <= scanned.size[0]
        assert 0 <= y0 < y1 <= scanned.size[1]
        for actual, expected in zip(dark, (x0, y0, x1, y1), strict=True):
            assert abs(actual - expected) <= 6, (scan, dark, quad)
        assert scanned != page


def test_scan_quads_follow_a_wide_row_that_its_bbox_overstates() -> None:
    # A full-width table row: on a rotated page its axis-aligned box swallows neighbours.
    page = Image.new("RGB", (1275, 1650), "white")
    row = (60.0, 800.0, 1215.0, 830.0)
    ImageDraw.Draw(page).rectangle(row, fill="black")
    scanned, (quad,), angle = apply_scan(page, [row], "heavy", seed=3)
    assert abs(angle) >= 1.0
    _, y0, _, y1 = quad_bbox(quad)
    assert y1 - y0 > 50  # the bbox is far taller than the 30 px row
    # Every dark pixel lies inside the quad (within 3 px), and the quad keeps the row's size.
    mask = scanned.convert("L").point([255 if v < 70 else 0 for v in range(256)])
    width = mask.size[0]
    data = mask.tobytes()
    dark = [(i % width, i // width) for i in range(0, len(data), 7) if data[i]]
    assert dark
    assert all(_distance_outside(quad, point) <= 3 for point in dark)
    (tlx, tly), (trx, try_), _, (blx, bly) = quad
    assert abs(math.dist((tlx, tly), (trx, try_)) - 1155) <= 2
    assert abs(math.dist((tlx, tly), (blx, bly)) - 30) <= 2


def _distance_outside(quad: list[tuple[float, float]], point: tuple[int, int]) -> float:
    """How far a point lies outside a convex quad (0 when inside)."""
    worst = 0.0
    for (ax, ay), (bx, by) in zip(quad, quad[1:] + quad[:1], strict=True):
        edge = math.dist((ax, ay), (bx, by))
        # Corners run clockwise in image coordinates, so inside is a non-negative cross product.
        cross = ((bx - ax) * (point[1] - ay) - (by - ay) * (point[0] - ax)) / edge
        worst = max(worst, -cross)
    return worst


def test_truth_records_scan_rotation_for_every_invoice() -> None:
    for invoice in build_v1_batch(seed=304):
        rotation = invoice["scan_rotation_deg"]
        if invoice["scan"] == "none":
            assert rotation == 0.0
        else:
            low = 0.3 if invoice["scan"] == "light" else 1.0
            high = 1.0 if invoice["scan"] == "light" else 2.5
            assert low <= abs(rotation) <= high


def test_recorded_rotation_matches_the_rotation_the_scan_applies() -> None:
    page = Image.new("RGB", (200, 260), "white")
    for scan in ("none", "light", "heavy"):
        for seed in (1, 30_400_007):
            _, _, angle = apply_scan(page, [], scan, seed)
            assert scan_rotation(scan, seed) == angle
