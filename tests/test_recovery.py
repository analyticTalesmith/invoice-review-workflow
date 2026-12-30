"""Bounded recovery (ADR 0014): fixed rules pick up to three read-only steps; a recovery
counts only when the checks pass and OCR confirms every value the verdict rests on."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from invoice_processing.extraction import OcrLine
from invoice_processing.recovery import MAX_STEPS, Change, changed_values, eligible, recover
from invoice_processing.verdict import decide
from invoice_processing.vision import VisionFields, VisionLine, VisionTax
from test_verdict import CONTEXT, balanced_read, ocr_of

PAGE = Path("page.png")
Box = tuple[int, int, int, int] | None


def printed(read: VisionFields) -> list[OcrLine]:
    """OCR of every key field, plus each line (quantity, unit price, amount), each tax and any
    shipping or discount on its own row, as an invoice prints them."""
    lines = ocr_of(read)
    amounts = [
        f"{line.description} {line.qty} ${line.unit_price:,.2f} ${line.amount:,.2f}"
        for line in read.line_items
    ]
    amounts += [f"{tax.label} ${tax.amount:,.2f}" for tax in read.taxes]
    amounts += [f"Shipping ${read.shipping:,.2f}"] if read.shipping else []
    amounts += [f"Discount -${read.discount:,.2f}"] if read.discount else []
    top = lines[-1].bbox[3]
    return lines + [
        OcrLine(
            text=t, page=1, bbox=(40, top + 10 + 30 * i, 600, top + 30 + 30 * i), confidence=0.9
        )
        for i, t in enumerate(amounts)
    ]


class FakeRegions:
    """Region reads with prepared answers; records every call."""

    def __init__(
        self, ocr: list[OcrLine] | None = None, vision: VisionFields | None = None
    ) -> None:
        self._ocr = ocr or []
        self._vision = vision or VisionFields()
        self.calls: list[tuple[str, Box]] = []

    def ocr(self, page: Path, box: Box) -> list[OcrLine]:
        self.calls.append(("ocr", box))
        return self._ocr

    def vision(self, page: Path, box: Box) -> VisionFields:
        self.calls.append(("vision", box))
        return self._vision


def with_text(lines: list[OcrLine], start: str, text: str) -> list[OcrLine]:
    return [replace(line, text=text) if line.text.startswith(start) else line for line in lines]


CONTEXT_PELLRIDGE = replace(CONTEXT, known_vendors=frozenset({"Pellridge Pest Control"}))


def test_a_misread_vendor_is_settled_by_the_vendor_lookup() -> None:
    page = balanced_read(vendor_name="Pellridge Pest Control")
    read = page.model_copy(update={"vendor_name": "Bellridge Pest Control"})
    regions = FakeRegions()
    result = recover(read, printed(page), CONTEXT_PELLRIDGE, page=PAGE, regions=regions)
    assert result.resolved
    assert result.decision.verdict == "accept"
    assert result.read.vendor_name == "Pellridge Pest Control"
    assert [step.tool for step in result.steps] == ["vendor_lookup"]
    assert regions.calls == []  # the lookup reads nothing new


def test_a_lookalike_vendor_is_not_turned_into_a_known_one() -> None:
    # The page itself prints the lookalike: no known name is on it.
    read = balanced_read(vendor_name="Bellridge Pest Control")
    lines = printed(read)
    result = recover(read, lines, CONTEXT_PELLRIDGE, page=PAGE, regions=FakeRegions(lines))
    assert not result.resolved
    assert result.read.vendor_name == "Bellridge Pest Control"
    assert result.decision.verdict == decide(read, lines, CONTEXT_PELLRIDGE).verdict


def test_an_enlarged_re_read_settles_a_total_the_readers_disagree_on() -> None:
    read = balanced_read()
    lines = with_text(printed(read), "Total", "Total $2.63")  # OCR lost the leading group
    regions = FakeRegions(ocr=[OcrLine("Total $263.00", 1, (40, 220, 600, 240), 0.97)])
    assert decide(read, lines, CONTEXT).verdict == "review"
    result = recover(read, lines, CONTEXT, page=PAGE, regions=regions)
    assert result.resolved
    assert [(step.tool, step.field) for step in result.steps] == [("reread_field", "total_cents")]
    assert regions.calls[0][0] == "ocr" and regions.calls[0][1] is not None  # a region


def test_a_second_reading_clears_a_tax_flag_that_came_from_a_misread() -> None:
    page = balanced_read()
    misread = page.model_copy(
        update={"taxes": [VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=16.25)]}
    )
    lines = printed(page)
    # The misread tax also unbalances the total: both flags are arithmetic.
    assert decide(misread, lines, CONTEXT).failures == ["tax_mismatch", "total_mismatch"]
    regions = FakeRegions(ocr=[], vision=page)
    result = recover(misread, lines, CONTEXT, page=PAGE, regions=regions)
    assert result.resolved
    assert result.read.taxes[0].amount == 13.0
    assert [step.tool for step in result.steps] == ["reread_amounts"]
    assert {kind for kind, _ in regions.calls} == {"ocr", "vision"}  # both readers


def test_a_second_reading_ocr_does_not_back_is_not_used() -> None:
    page = balanced_read()
    misread = page.model_copy(
        update={"taxes": [VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=16.25)]}
    )
    lines = printed(misread)  # the page OCR reads prints 16.25, not the 13.00 that balances
    result = recover(misread, lines, CONTEXT, page=PAGE, regions=FakeRegions(vision=page))
    assert not result.resolved
    assert result.decision.failures == ["tax_mismatch", "total_mismatch"]
    assert result.read == misread


def test_a_real_arithmetic_error_is_not_cleared() -> None:
    wrong = balanced_read(  # no misread tax mark explains 14.00
        taxes=[VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=14.0)], total=264.0
    )
    lines = printed(wrong)  # the page really prints the wrong tax
    result = recover(wrong, lines, CONTEXT, page=PAGE, regions=FakeRegions(lines, vision=wrong))
    assert not result.resolved
    assert result.decision.failures == ["tax_mismatch"]
    # Both readers agree on the printed tax, but a tax alone is not called an invoice error:
    # on correct pages it is usually a line's tax mark that was misread.
    assert not result.printed_error


def test_printed_amounts_that_do_not_add_up_are_an_invoice_error() -> None:
    wrong = balanced_read(total=273.0)  # 250 + 13 is 263
    lines = printed(wrong)
    result = recover(wrong, lines, CONTEXT, page=PAGE, regions=FakeRegions(lines, vision=wrong))
    assert not result.resolved
    assert result.printed_error


def test_a_page_the_second_reading_cannot_back_is_not_called_wrong() -> None:
    page = balanced_read()
    misread = page.model_copy(
        update={"taxes": [SIX_FIVE.model_copy(update={"amount": 16.25})], "total": 266.25}
    )
    lines = printed(page)  # the page prints 13.00; the second reading repeats the misread
    result = recover(misread, lines, CONTEXT, page=PAGE, regions=FakeRegions(vision=misread))
    assert not result.resolved and not result.printed_error


LAPTOP = VisionLine(
    description="Laptop setup", qty=2, unit_price=100.0, amount=200.0, tax_category="standard"
)
TRAINING = VisionLine(
    description="Training", qty=1, unit_price=50.0, amount=50.0, tax_category="exempt"
)
SIX_FIVE = VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=13.0)


def not_cleared(wrong: VisionFields, bent: VisionFields, first_verdict: str = "flag") -> None:
    """The page really prints ``wrong``, and the first reading is faithful; a second reading
    that bends a value so the arithmetic passes must not clear it."""
    lines = printed(wrong)
    before = decide(wrong, lines, CONTEXT)
    assert before.verdict == first_verdict and eligible(before.verdict, before.failures)
    assert decide(bent, printed(bent), CONTEXT).verdict == "accept"  # the bend balances
    result = recover(wrong, lines, CONTEXT, page=PAGE, regions=FakeRegions(vision=bent))
    assert not result.resolved
    assert result.read == wrong and result.decision.failures == before.failures


def test_a_bent_unit_price_does_not_clear_a_real_line_error() -> None:
    line = LAPTOP.model_copy(update={"amount": 210.0})  # prints 2 x $100.00 = $210.00
    tax = SIX_FIVE.model_copy(update={"amount": 13.65})
    wrong = balanced_read(line_items=[line, TRAINING], subtotal=260.0, taxes=[tax], total=273.65)
    bent = wrong.model_copy(
        update={"line_items": [line.model_copy(update={"unit_price": 105.0}), TRAINING]}
    )
    not_cleared(wrong, bent)


def test_a_bent_quantity_does_not_clear_a_real_line_error() -> None:
    line = LAPTOP.model_copy(update={"amount": 300.0})  # prints 2 x $100.00 = $300.00
    tax = SIX_FIVE.model_copy(update={"amount": 19.5})
    wrong = balanced_read(line_items=[line, TRAINING], subtotal=350.0, taxes=[tax], total=369.5)
    bent = wrong.model_copy(update={"line_items": [line.model_copy(update={"qty": 3}), TRAINING]})
    not_cleared(wrong, bent)


def test_a_dropped_line_does_not_clear_a_real_sum_error() -> None:
    extra = VisionLine(description="Cables", qty=1, unit_price=30.0, amount=30.0)
    wrong = balanced_read(line_items=[LAPTOP, TRAINING, extra])  # lines sum to 280, subtotal 250
    bent = wrong.model_copy(update={"line_items": [LAPTOP, TRAINING]})
    not_cleared(wrong, bent)


def test_a_bent_tax_rate_does_not_clear_a_real_tax_error() -> None:
    tax = SIX_FIVE.model_copy(update={"amount": 16.0})  # 6.5% of $200.00 is $13.00
    wrong = balanced_read(taxes=[tax], total=266.0)
    bent = wrong.model_copy(update={"taxes": [tax.model_copy(update={"rate_percent": 8.0})]})
    not_cleared(wrong, bent)


def test_a_bent_tax_category_does_not_clear_a_real_tax_error() -> None:
    tax = SIX_FIVE.model_copy(update={"amount": 16.25})  # 6.5% of all $250.00, exempt line too
    wrong = balanced_read(taxes=[tax], total=266.25)
    taxed = TRAINING.model_copy(update={"tax_category": "standard"})
    bent = wrong.model_copy(update={"line_items": [LAPTOP, taxed]})
    # It looks the same as a misread mark, so it is a review, and never cleared.
    not_cleared(wrong, bent, first_verdict="review")


def test_an_invented_charge_does_not_clear_a_real_total_error() -> None:
    wrong = balanced_read(total=273.0)  # 250 + 13 is 263
    not_cleared(wrong, wrong.model_copy(update={"shipping": 10.0}))


def test_a_tax_relabelled_as_shipping_does_not_clear_a_real_tax_error() -> None:
    local = VisionTax(label="Local tax (1%)", rate_percent=1.0, amount=9.0)  # 1% of 200 is 2
    wrong = balanced_read(taxes=[SIX_FIVE, local], total=272.0)
    bent = wrong.model_copy(update={"taxes": [SIX_FIVE], "shipping": 9.0})
    not_cleared(wrong, bent)


def test_freight_the_first_reading_took_for_a_tax_is_read_again_as_shipping() -> None:
    page = balanced_read(shipping=9.0, total=272.0)
    freight = VisionTax(label="FRT", rate_percent=None, amount=9.0)
    misread = page.model_copy(update={"taxes": [SIX_FIVE, freight], "shipping": None})
    lines = printed(page)
    assert decide(misread, lines, CONTEXT).verdict != "accept"
    result = recover(misread, lines, CONTEXT, page=PAGE, regions=FakeRegions(vision=page))
    assert result.resolved
    assert result.read.shipping == 9.0 and len(result.read.taxes) == 1


def test_a_printed_tax_rate_is_not_taken_for_an_amount() -> None:
    page = balanced_read(
        taxes=[VisionTax(label="Sales tax (6.50%)", rate_percent=6.5, amount=13.0)]
    )
    misread = page.model_copy(update={"total": 236.0})
    lines = printed(page)  # prints "6.50%", which must not count as $6.50
    result = recover(misread, lines, CONTEXT, page=PAGE, regions=FakeRegions(vision=page))
    assert result.resolved


def test_an_unread_quantity_is_filled_from_what_ocr_reads() -> None:
    page = balanced_read()
    unread = page.model_copy(
        update={"line_items": [LAPTOP.model_copy(update={"qty": None}), TRAINING]}
    )
    lines = printed(page)
    assert decide(unread, lines, CONTEXT).verdict == "review"
    result = recover(unread, lines, CONTEXT, page=PAGE, regions=FakeRegions(vision=page))
    assert result.resolved
    assert result.read.line_items[0].qty == 2


def test_a_known_name_inside_a_longer_printed_name_is_not_adopted() -> None:
    # The page prints an unknown vendor whose name starts with a known one.
    page = balanced_read(vendor_name="Ninefold IT Support Co")
    misread = page.model_copy(update={"vendor_name": "Ninefold IT Suport Co"})
    lines = printed(page)
    assert decide(page, lines, CONTEXT).failures == ["unknown_vendor"]
    result = recover(misread, lines, CONTEXT, page=PAGE, regions=FakeRegions(lines))
    assert not result.resolved
    assert result.read.vendor_name == "Ninefold IT Suport Co"


def test_what_a_recovery_changed_is_listed() -> None:
    page = balanced_read()
    misread = page.model_copy(
        update={"taxes": [SIX_FIVE.model_copy(update={"amount": 16.25})], "vendor_name": "X"}
    )
    assert changed_values(misread, page) == [
        Change("vendor_name", "X", "Ninefold IT Support"),
        Change("tax 1 amount", "16.25", "13.00"),
    ]


def test_a_history_flag_is_never_touched() -> None:
    read = balanced_read()
    regions = FakeRegions()
    result = recover(
        read, printed(read), replace(CONTEXT, earlier=(_ledger_copy(read),)), page=PAGE,
        regions=regions,
    )  # fmt: skip
    assert result.decision.failures == ["duplicate_copy"]
    assert not result.resolved and result.steps == ()
    assert regions.calls == []


def _ledger_copy(read: VisionFields):  # noqa: ANN202
    from invoice_processing.verdict import ledger_entry

    return ledger_entry("inv-earlier", read, decide(read, printed(read), CONTEXT), "2026-03-03")


def test_recovery_stops_after_the_step_limit() -> None:
    read = balanced_read()
    # Only the amounts and the total are printed legibly: six key fields stay unconfirmed.
    keep = ("Laptop", "Training", "Sales", "Total")
    lines = [line for line in printed(read) if line.text.startswith(keep)]
    regions = FakeRegions()  # re-reads find nothing
    result = recover(read, lines, CONTEXT, page=PAGE, regions=regions)
    assert not result.resolved
    assert len(result.steps) == MAX_STEPS
    assert len({(step.tool, step.field) for step in result.steps}) == MAX_STEPS
    assert result.read == read and result.lines == lines


@pytest.mark.parametrize(
    ("verdict", "failures", "expected"),
    [
        ("review", [], True),
        ("flag", ["tax_mismatch"], True),
        ("flag", ["line_sum_mismatch", "total_mismatch"], True),
        ("flag", ["tax_mismatch", "duplicate_copy"], False),
        ("flag", ["due_before_issue"], False),
        ("flag", ["missing_total"], False),
        ("accept", [], False),
    ],
)
def test_recovery_may_clear_reviews_and_arithmetic_flags_only(
    verdict: str, failures: list[str], expected: bool
) -> None:
    assert eligible(verdict, failures) is expected
