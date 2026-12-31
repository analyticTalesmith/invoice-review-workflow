"""From a vision reading and its OCR check to a verdict: accept, flag or review."""

from dataclasses import replace
from datetime import date

import pytest

from invoice_processing.checks import CheckContext, reference_failures
from invoice_processing.extraction import OcrLine
from invoice_processing.ledger import LedgerEntry
from invoice_processing.verdict import check_record, decide, ledger_entry
from invoice_processing.vision import VisionFields, VisionLine, VisionTax

CONTEXT = CheckContext(date(2026, 3, 9), frozenset({"Ninefold IT Support"}))


def balanced_read(**changes: object) -> VisionFields:
    read = VisionFields(
        vendor_name="Ninefold IT Support",
        vendor_tax_id="00-5488175",
        invoice_number="NF01114",
        issue_date="2026-03-02",
        due_date="2026-04-01",
        line_items=[
            VisionLine(
                description="Laptop setup",
                qty=2,
                unit_price=100.0,
                amount=200.0,
                tax_category="standard",
            ),
            VisionLine(
                description="Training",
                qty=1,
                unit_price=50.0,
                amount=50.0,
                tax_category="exempt",
            ),
        ],
        subtotal=250.0,
        taxes=[VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=13.0)],
        shipping=None,
        discount=None,
        total=263.0,
    )
    return read.model_copy(update=changes)


def ocr_of(read: VisionFields) -> list[OcrLine]:
    """OCR lines that print every value the reading holds, each on its own row."""
    texts = [
        read.vendor_name,
        f"EIN {read.vendor_tax_id}",
        f"Invoice # {read.invoice_number}",
        f"Date {read.issue_date}",
        f"Due date {read.due_date}",
        f"Subtotal ${read.subtotal:,.2f}" if read.subtotal is not None else None,
        f"Total ${read.total:,.2f}" if read.total is not None else None,
    ]
    return [
        OcrLine(text=t, page=1, bbox=(40, 40 + 30 * i, 600, 60 + 30 * i), confidence=0.95)
        for i, t in enumerate(t for t in texts if t)
    ]


def test_the_record_holds_cents_rates_and_categories() -> None:
    record = check_record(balanced_read())
    assert record is not None
    assert record["line_items"][0] == {
        "description": "Laptop setup",
        "qty": 2,
        "unit_price_cents": 10_000,
        "amount_cents": 20_000,
        "tax_category": "standard",
    }
    assert record["taxes"] == [
        {"label": "Sales tax (6.5%)", "category": "standard", "rate": 0.065, "amount_cents": 1_300}
    ]
    assert (record["subtotal_cents"], record["total_cents"]) == (25_000, 26_300)
    assert (record["shipping_cents"], record["discount_cents"]) == (0, 0)


def test_a_record_cannot_be_built_from_a_missing_amount() -> None:
    lines = balanced_read().line_items
    unreadable = [lines[0].model_copy(update={"amount": None}), lines[1]]
    assert check_record(balanced_read(line_items=unreadable)) is None
    assert check_record(balanced_read(subtotal=None)) is None


def test_a_balanced_confirmed_invoice_is_accepted() -> None:
    read = balanced_read()
    verdict = decide(read, ocr_of(read), CONTEXT)
    assert (verdict.verdict, verdict.failures, verdict.unconfirmed) == ("accept", [], [])


def test_a_failed_check_flags_the_invoice_with_its_detail() -> None:
    read = balanced_read(total=300.0)
    verdict = decide(read, ocr_of(read), CONTEXT)
    assert (verdict.verdict, verdict.failures) == ("flag", ["total_mismatch"])


def test_a_field_ocr_cannot_confirm_sends_a_clean_invoice_to_review() -> None:
    read = balanced_read()
    lines = [line for line in ocr_of(read) if "NF01114" not in line.text]
    verdict = decide(read, lines, CONTEXT)
    assert (verdict.verdict, verdict.unconfirmed) == ("review", ["invoice_number"])


def test_an_unreadable_amount_sends_the_invoice_to_review() -> None:
    read = balanced_read(subtotal=None)
    verdict = decide(read, ocr_of(read), CONTEXT)
    assert verdict.verdict == "review"
    assert verdict.unreadable


def test_a_value_labelled_for_another_field_counts_as_not_printed() -> None:
    read = balanced_read(total=250.0)  # the subtotal, read as the total
    lines = [line for line in ocr_of(read) if not line.text.startswith("Total")]
    verdict = decide(read, lines, CONTEXT)
    assert verdict.verdict == "flag"
    assert verdict.failures == ["missing_total"]


def test_vendor_identity_ignores_case_and_spacing() -> None:
    fields = {
        "vendor_name": "NINEFOLD  IT SUPPORT",
        "invoice_number": "NF01114",
        "vendor_tax_id": "00-5488175",
    }
    assert reference_failures(fields, CONTEXT) == []


def test_a_tax_is_reduced_only_when_its_label_says_so() -> None:
    lines = balanced_read().line_items
    reduced = [lines[0], lines[1].model_copy(update={"tax_category": "reduced"})]
    taxes = [
        VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=13.0),
        VisionTax(label="Reduced-rate tax (2%)", rate_percent=2.0, amount=1.0),
    ]
    record = check_record(balanced_read(line_items=reduced, taxes=taxes, total=264.0))
    assert record is not None
    assert [tax["category"] for tax in record["taxes"]] == ["standard", "reduced"]


def test_a_total_ocr_cannot_find_counts_as_not_printed() -> None:
    read = balanced_read(total=265.0)  # the model's own sum: the page prints no total
    lines = [line for line in ocr_of(read) if not line.text.startswith("Total")]
    verdict = decide(read, lines, CONTEXT)
    assert (verdict.verdict, verdict.failures, verdict.unconfirmed) == (
        "flag",
        ["missing_total"],
        [],
    )


def test_a_check_on_a_value_ocr_did_not_confirm_is_not_a_flag() -> None:
    read = balanced_read(vendor_name="Ninefoid IT Support")  # a misread: OCR prints it right
    lines = [line for line in ocr_of(read) if "Ninefoid" not in line.text]
    verdict = decide(read, lines, CONTEXT)
    assert (verdict.verdict, verdict.failures, verdict.unconfirmed) == (
        "review",
        [],
        ["vendor_name"],
    )


def test_a_tax_at_zero_percent_with_an_amount_is_not_a_tax() -> None:
    taxes = [*balanced_read().taxes, VisionTax(label="Freight", rate_percent=0.0, amount=10.9)]
    assert check_record(balanced_read(taxes=taxes)) is None


def copy_context(read: VisionFields) -> CheckContext:
    record = check_record(read)
    assert record is not None
    earlier = LedgerEntry.from_record("inv-7", record, "accept")
    return CheckContext(date(2026, 3, 9), frozenset({"Ninefold IT Support"}), (earlier,))


def test_a_second_copy_is_flagged_with_the_invoice_it_copies() -> None:
    read = balanced_read()
    decision = decide(read, ocr_of(read), copy_context(read))
    assert decision.verdict == "flag"
    assert decision.failures == ["duplicate_copy"]
    assert decision.related == {"duplicate_copy": "inv-7"}


def test_a_copy_matched_on_a_date_ocr_did_not_confirm_goes_to_review() -> None:
    read = balanced_read()
    lines = [line for line in ocr_of(read) if not line.text.startswith("Date")]
    decision = decide(read, lines, copy_context(read))
    assert decision.verdict == "review"
    assert decision.unconfirmed == ["issue_date"]
    # Not a flag on an unconfirmed value, but the reviewer is told which invoice it may copy.
    assert (decision.failures, decision.related) == ([], {})
    assert decision.suspected == {"duplicate_copy": "inv-7"}
    assert decision.related == {}


def test_the_ledger_keeps_the_values_the_checks_used() -> None:
    read = balanced_read(total=999.0)  # the page prints no total: treated as not printed
    lines = [line for line in ocr_of(balanced_read()) if not line.text.startswith("Total")]
    decision = decide(read, lines, CONTEXT)
    entry = ledger_entry("inv-9", read, decision, "2026-03-04")
    assert entry == LedgerEntry(
        "inv-9",
        "Ninefold IT Support",
        "NF01114",
        "2026-03-02",
        None,
        (5_000, 20_000),
        "flag",
        "2026-03-04",
    )


def unreadable_tax(read: VisionFields) -> VisionFields:
    """The same page with its tax rate unread: the arithmetic cannot run."""
    tax = read.taxes[0].model_copy(update={"rate_percent": None})
    return read.model_copy(update={"taxes": [tax]})


def test_an_unreadable_page_still_enters_the_ledger_by_its_key_fields() -> None:
    read = unreadable_tax(balanced_read())
    decision = decide(read, ocr_of(read), CONTEXT)
    assert decision.unreadable
    entry = ledger_entry("inv-9", read, decision, "2026-03-04")
    assert entry == LedgerEntry(
        "inv-9",
        "Ninefold IT Support",
        "NF01114",
        "2026-03-02",
        26_300,
        (5_000, 20_000),
        "review",
        "2026-03-04",
    )


def test_a_copy_is_flagged_even_when_its_arithmetic_cannot_run() -> None:
    read = balanced_read()
    copy = unreadable_tax(read)
    decision = decide(copy, ocr_of(copy), copy_context(read))
    assert decision.unreadable
    assert decision.verdict == "flag"
    assert decision.failures == ["duplicate_copy"]


def test_a_total_the_readers_disagree_on_goes_to_review_with_both_values() -> None:
    read = balanced_read()
    lines = [
        replace(line, text="Total $268.00") if line.text.startswith("Total") else line
        for line in ocr_of(read)
    ]
    decision = decide(read, lines, CONTEXT)
    assert decision.verdict == "review"
    assert decision.failures == []
    assert decision.disagreements == {"total_cents": (26_300, 26_800)}


def test_a_confirmed_invoice_has_a_high_confidence_and_an_unconfirmed_one_a_low() -> None:
    read = balanced_read()
    confirmed = decide(read, ocr_of(read), CONTEXT)
    lines = [line for line in ocr_of(read) if "NF01114" not in line.text]
    unconfirmed = decide(read, lines, CONTEXT)
    assert confirmed.confidence > 0.95
    assert unconfirmed.confidence < 0.5


def test_a_field_the_reviewer_confirmed_counts_as_confirmed() -> None:
    # The reviewer corrected the total to a value OCR never printed: the person, not OCR,
    # vouches for it, so it is neither a missing total nor unconfirmed.
    read = balanced_read(total=263.0)
    lines = [line for line in ocr_of(read) if not line.text.startswith("Total")]
    unaided = decide(read, lines, CONTEXT)
    assert unaided.verdict == "flag"
    confirmed = decide(read, lines, CONTEXT, confirmed=frozenset({"total_cents"}))
    assert confirmed.verdict == "accept"
    assert "total_cents" not in confirmed.unconfirmed


def with_categories(*categories: str) -> list[VisionLine]:
    """The balanced read's lines, with the tax categories the model gave them."""
    lines = balanced_read().line_items
    return [
        line.model_copy(update={"tax_category": category})
        for line, category in zip(lines, categories, strict=True)
    ]


def test_a_tax_that_fits_one_misread_mark_goes_to_review_not_flag() -> None:
    # The page marks the second line exempt; the model read it as taxed.
    read = balanced_read(line_items=with_categories("standard", "standard"))
    decision = decide(read, ocr_of(read), CONTEXT)
    assert (decision.verdict, decision.failures) == ("review", ["tax_category_unclear"])


def test_a_mark_misread_on_every_line_goes_to_review_not_flag() -> None:
    # A "taxed" column mark read as exempt on all lines, as on one development page.
    read = balanced_read(
        line_items=with_categories("exempt", "exempt"),
        taxes=[VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=16.25)],
        total=266.25,
    )
    decision = decide(read, ocr_of(read), CONTEXT)
    assert (decision.verdict, decision.failures) == ("review", ["tax_category_unclear"])


def test_a_reduced_line_read_as_exempt_goes_to_review_not_flag() -> None:
    read = balanced_read(
        taxes=[
            VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=13.0),
            VisionTax(label="Reduced-rate tax (2%)", rate_percent=2.0, amount=1.0),
        ],
        total=264.0,
    )
    decision = decide(read, ocr_of(read), CONTEXT)
    assert (decision.verdict, decision.failures) == ("review", ["tax_category_unclear"])


def test_a_tax_no_misread_mark_explains_is_still_flagged() -> None:
    read = balanced_read(
        taxes=[VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=14.0)], total=264.0
    )
    decision = decide(read, ocr_of(read), CONTEXT)
    assert (decision.verdict, decision.failures) == ("flag", ["tax_mismatch"])


def test_a_misread_mark_does_not_excuse_another_failure() -> None:
    read = balanced_read(line_items=with_categories("standard", "standard"), total=300.0)
    decision = decide(read, ocr_of(read), CONTEXT)
    assert decision.verdict == "flag"
    assert set(decision.failures) == {"tax_mismatch", "total_mismatch"}


def test_a_shortened_lookalike_vendor_is_not_accepted_as_the_known_one() -> None:
    read = balanced_read()  # the model shortened the printed name to the known vendor's
    lines = [
        replace(line, text="Ninefold IT Support Co") if line.text == read.vendor_name else line
        for line in ocr_of(read)
    ]
    decision = decide(read, lines, CONTEXT)
    assert (decision.verdict, decision.unconfirmed) == ("review", ["vendor_name"])


def row(text: str, amount: str, y: int) -> list[OcrLine]:
    """A label and its amount as OCR reads a wide table row: two lines, side by side."""
    return [
        OcrLine(text=text, page=1, bbox=(700, y, 900, y + 20), confidence=0.95),
        OcrLine(text=amount, page=1, bbox=(1000, y, 1100, y + 20), confidence=0.95),
    ]


def test_an_amount_the_reading_does_not_use_sends_a_clean_invoice_to_review() -> None:
    read = balanced_read()
    lines = ocr_of(read) + row("Deposit received", "-$78.90", 500) + row("Left", "$184.10", 530)
    decision = decide(read, lines, CONTEXT)
    assert (decision.verdict, decision.failures) == ("review", [])
    assert [(a.cents, a.text) for a in decision.unused_amounts] == [
        (-7890, "Deposit received -$78.90"),
        (18410, "Left $184.10"),
    ]


def test_amounts_the_reading_uses_are_not_raised() -> None:
    read = balanced_read(discount=-10.0, total=253.0)
    printed = ["Laptop setup 2 $100.00 $200.00", "Tax $13.00", "Less $10.00", "Please pay $253.00"]
    lines = ocr_of(read) + [
        OcrLine(text=t, page=1, bbox=(40, 500 + 30 * i, 900, 520 + 30 * i), confidence=0.95)
        for i, t in enumerate(printed)
    ]
    decision = decide(read, lines, CONTEXT)
    assert (decision.verdict, decision.unused_amounts) == ("accept", [])


def test_a_zero_balance_is_not_raised() -> None:
    read = balanced_read()
    decision = decide(read, ocr_of(read) + row("Previous balance", "$0.00", 500), CONTEXT)
    assert (decision.verdict, decision.unused_amounts) == ("accept", [])


def test_an_unused_amount_printed_twice_is_raised_once() -> None:
    read = balanced_read()
    lines = ocr_of(read) + row("Deposit", "$78.90", 500) + row("Deposit", "$78.90", 530)
    assert len(decide(read, lines, CONTEXT).unused_amounts) == 1


def test_a_total_the_readers_disagree_on_is_not_raised_again_as_unused() -> None:
    read = balanced_read()
    decision = decide(read, ocr_of(balanced_read(total=268.0)), CONTEXT)
    assert "total_cents" in decision.disagreements
    assert decision.unused_amounts == []


def test_an_unused_amount_does_not_soften_a_flag() -> None:
    read = balanced_read(vendor_name="Unknown Traders")
    decision = decide(read, ocr_of(read) + row("Deposit", "$78.90", 500), CONTEXT)
    assert (decision.verdict, decision.failures) == ("flag", ["unknown_vendor"])
    assert len(decision.unused_amounts) == 1


def terms_line(text: str) -> OcrLine:
    return OcrLine(text=text, page=1, bbox=(40, 400, 600, 420), confidence=0.95)


def test_a_due_date_that_does_not_fit_the_printed_terms_goes_to_review_not_flag() -> None:
    read = balanced_read(due_date="2026-03-12")  # ten days after issue
    decision = decide(read, [*ocr_of(read), terms_line("Terms: Net 30")], CONTEXT)
    assert (decision.verdict, decision.failures) == ("review", ["due_date_not_terms"])


@pytest.mark.parametrize("text", ["Terms: Net 30", "Payment terms Net30", "2% 10, net 30 days"])
def test_a_due_date_that_fits_the_printed_terms_passes(text: str) -> None:
    read = balanced_read()  # issued March 2, due April 1
    assert decide(read, [*ocr_of(read), terms_line(text)], CONTEXT).verdict == "accept"


@pytest.mark.parametrize("text", ["Net due $263.00", "Net 250.00", "Net 1,250", "Net 30.5 kg"])
def test_a_net_amount_is_not_payment_terms(text: str) -> None:
    read = balanced_read()
    decision = decide(read, [*ocr_of(read), terms_line(text)], CONTEXT)
    assert "due_date_not_terms" not in decision.failures


def test_two_different_terms_on_a_page_settle_nothing() -> None:
    read = balanced_read()
    lines = [*ocr_of(read), terms_line("Terms: Net 10"), terms_line("Contracts: Net 60")]
    assert decide(read, lines, CONTEXT).verdict == "accept"


def test_terms_are_not_compared_with_a_date_ocr_did_not_confirm() -> None:
    read = balanced_read(due_date="2026-03-12")
    lines = [line for line in ocr_of(read) if "Due date" not in line.text]
    decision = decide(read, [*lines, terms_line("Terms: Net 30")], CONTEXT)
    assert (decision.verdict, decision.failures) == ("review", [])


def test_a_due_date_before_the_issue_date_is_reported_once() -> None:
    read = balanced_read(due_date="2026-02-20")
    decision = decide(read, [*ocr_of(read), terms_line("Terms: Net 30")], CONTEXT)
    assert (decision.verdict, decision.failures) == ("flag", ["due_before_issue"])


def test_terms_that_do_not_fit_do_not_soften_a_flag() -> None:
    read = balanced_read(due_date="2026-03-12", total=300.0)
    decision = decide(read, [*ocr_of(read), terms_line("Terms: Net 30")], CONTEXT)
    assert decision.verdict == "flag"
    assert set(decision.failures) == {"total_mismatch", "due_date_not_terms"}
