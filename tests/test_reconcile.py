"""Reconcile vision-model fields with OCR lines: normalization, confirmation, evidence."""

import pytest

from invoice_processing.extraction import OcrLine
from invoice_processing.reconcile import (
    date_renderings,
    normalize_invoice_number,
    normalize_tax_id,
    reconcile,
)
from invoice_processing.vision import VisionFields


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        ("FPWo8109", "FPW08109"),
        ("CWSO8522", "CWS08522"),
        ("QOG05661", "QOG05661"),  # a real letter O in the vendor prefix stays
        ("Ref. SPC03502", "SPC03502"),
        ("Invoice # LB-o7887", "LB-07887"),
        ("No. NF01114", "NF01114"),
        (None, None),
    ],
)
def test_normalize_invoice_number(read: str | None, expected: str | None) -> None:
    assert normalize_invoice_number(read) == expected


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        ("oo-3853346", "00-3853346"),
        ("EIN 00-2662841", "00-2662841"),
        ("Federal Tax ID: 0O-1119235", "00-1119235"),
        ("00-307967", "00-307967"),  # a malformed ID is kept as printed
        (None, None),
    ],
)
def test_normalize_tax_id(read: str | None, expected: str | None) -> None:
    assert normalize_tax_id(read) == expected


def test_date_renderings_cover_every_template_format_including_impossible_dates() -> None:
    assert {"2026-01-09", "01/09/2026", "January 09, 2026", "09 Jan 2026"} <= set(
        date_renderings("2026-01-09")
    )
    assert "February 30, 2026" in date_renderings("2026-02-30")


def line(text: str, top: int) -> OcrLine:
    return OcrLine(text=text, page=1, bbox=(100, top, 400, top + 20), confidence=0.9)


LINES = [
    line("Larchmere Bookkeeping", 10),
    line("Tax ID 0o-1119235", 40),
    line("Invoice number LB-o7887", 70),
    line("Invoice date 01/09/2026", 100),
    line("Subtotal $1,017.55", 130),
    line("Total (USD) $1,083.60", 160),
]


def test_reconcile_confirms_fields_ocr_also_read_and_keeps_their_evidence() -> None:
    read = VisionFields(
        vendor_name="Larchmere Bookkeeping",
        vendor_tax_id="00-1119235",
        invoice_number="LB-07887",
        issue_date="2026-01-09",
        subtotal=1017.55,
        total=1083.69,
    )
    fields = reconcile(read, LINES)
    assert fields["vendor_name"].value == "Larchmere Bookkeeping"
    assert fields["vendor_name"].status == "confirmed"
    assert fields["vendor_tax_id"].status == "confirmed"  # OCR's o is normalized too
    assert fields["invoice_number"].value == "LB-07887"
    assert fields["invoice_number"].evidence is not None
    assert fields["invoice_number"].evidence.bbox == (100, 70, 400, 90)
    assert fields["issue_date"].status == "confirmed"  # printed as 01/09/2026
    assert fields["subtotal_cents"].value == 101755
    assert fields["subtotal_cents"].status == "confirmed"


def test_reconcile_flags_a_value_ocr_did_not_read_and_marks_absent_fields() -> None:
    read = VisionFields(total=1083.69, due_date=None)
    fields = reconcile(read, LINES[:-1])  # no total line at all
    assert fields["total_cents"].value == 108369
    assert fields["total_cents"].status == "unconfirmed"
    assert fields["total_cents"].evidence is None
    assert fields["due_date"].status == "absent"
    assert fields["due_date"].value is None


def test_reconcile_confirms_a_value_ocr_split_across_two_lines() -> None:
    lines = [
        OcrLine(
            text="Date of issue February 26,", page=1, bbox=(300, 100, 520, 120), confidence=0.9
        ),
        OcrLine(text="2026", page=1, bbox=(470, 122, 520, 142), confidence=0.8),
        OcrLine(text="Tax ID 00-", page=1, bbox=(40, 200, 140, 220), confidence=0.9),
        OcrLine(text="9035817", page=1, bbox=(40, 216, 120, 242), confidence=0.9),  # boxes overlap
    ]
    fields = reconcile(VisionFields(issue_date="2026-02-26", vendor_tax_id="00-9035817"), lines)
    assert fields["issue_date"].status == "confirmed"
    assert fields["issue_date"].evidence is not None
    assert fields["issue_date"].evidence.bbox == (300, 100, 520, 142)
    assert fields["vendor_tax_id"].status == "confirmed"


def at(text: str, x0: int, top: int, x1: int) -> OcrLine:
    return OcrLine(text=text, page=1, bbox=(x0, top, x1, top + 20), confidence=0.9)


def test_a_value_labelled_for_another_field_is_flagged() -> None:
    lines = [
        at("Subtotal", 700, 500, 780),
        at("USD 967.09", 900, 500, 1000),
        at("PO number", 600, 100, 700),
        at("PO-17862", 750, 100, 840),
    ]
    fields = reconcile(VisionFields(total=967.09, invoice_number="PO-17862"), lines)
    assert fields["total_cents"].status == "unconfirmed"
    assert fields["total_cents"].reason == "labelled subtotal"
    assert fields["invoice_number"].status == "unconfirmed"
    assert fields["invoice_number"].reason == "labelled po"


def test_an_address_read_as_the_vendor_name_is_flagged() -> None:
    lines = [at("19 Pixel Alley", 40, 40, 200), at("Chattanooga, TN 37402", 40, 64, 260)]
    for vendor in ("19 Pixel Alley", "Chattanooga, TN 37402"):
        reading = reconcile(VisionFields(vendor_name=vendor), lines)["vendor_name"]
        assert reading.status == "unconfirmed"
        assert reading.reason == "looks like an address"


@pytest.mark.parametrize(
    "line_text",
    [
        "Total (USD) $1,083.69",
        "Amount due $1,083.69",
        "The sum of $1,083.69 is to be paid no later than 31 Jan 2026.",
        "Ref. QOG05661 $1,083.69",  # no label for the total: nothing to contradict it
    ],
)
def test_a_total_with_its_own_label_or_none_stays_confirmed(line_text: str) -> None:
    reading = reconcile(VisionFields(total=1083.69), [at(line_text, 40, 300, 900)])["total_cents"]
    assert reading.status == "confirmed"
    assert reading.reason is None


def test_dates_in_one_sentence_each_take_their_nearest_label() -> None:
    sentence = "This invoice was issued on February 26, 2026 and is due on March 28, 2026."
    fields = reconcile(
        VisionFields(issue_date="2026-02-26", due_date="2026-03-28"), [at(sentence, 40, 80, 1200)]
    )
    assert fields["issue_date"].status == "confirmed"
    assert fields["due_date"].status == "confirmed"


def test_a_ship_date_read_as_the_issue_date_is_flagged() -> None:
    lines = [at("Ship date", 600, 140, 700), at("02/24/2026", 750, 140, 860)]
    reading = reconcile(VisionFields(issue_date="2026-02-24"), lines)["issue_date"]
    assert reading.reason == "labelled ship_date"


def test_a_pure_label_line_above_the_value_counts_as_its_label() -> None:
    lines = [at("Subtotal", 900, 470, 1000), at("$967.09", 900, 494, 1000)]
    assert reconcile(VisionFields(total=967.09), lines)["total_cents"].reason == "labelled subtotal"


@pytest.mark.parametrize(
    ("label", "field", "read"),
    [
        ("Due date", "due_date", VisionFields(due_date="2026-03-05")),
        ("Payment Due", "due_date", VisionFields(due_date="2026-03-05")),
        ("Total credit", "total_cents", VisionFields(total=-1871.23)),
        ("Amount due", "total_cents", VisionFields(total=-1871.23)),
    ],
)
def test_multi_word_labels_are_read_whole(label: str, field: str, read: VisionFields) -> None:
    value = "03/05/2026" if field == "due_date" else "-$1,871.23"
    lines = [at(label, 600, 200, 700), at(value, 750, 200, 860)]
    assert reconcile(read, lines)[field].status == "confirmed"


def test_text_before_a_value_in_its_own_line_is_its_label_even_if_unknown() -> None:
    lines = [at("Tax ID 00-5488175", 40, 200, 300), at("Ref. TBX-08667", 400, 200, 600)]
    reading = reconcile(VisionFields(invoice_number="TBX-08667"), lines)["invoice_number"]
    assert (reading.status, reading.reason) == ("confirmed", None)


def test_a_neighbour_holding_its_own_value_is_not_a_label() -> None:
    lines = [at("EIN 00-5488175", 40, 200, 300), at("05/31/2026", 400, 200, 520)]
    reading = reconcile(VisionFields(issue_date="2026-05-31"), lines)["issue_date"]
    assert (reading.status, reading.reason) == ("confirmed", None)


def test_payable_by_labels_a_due_date_after_an_amount_due() -> None:
    sentence = "Amount now due: 7,238.75, payable by 06/15/2026 (Net 15)."
    fields = reconcile(
        VisionFields(due_date="2026-06-15", total=7238.75), [at(sentence, 40, 900, 1200)]
    )
    assert fields["due_date"].status == "confirmed"
    assert fields["total_cents"].status == "confirmed"


def test_a_bare_word_far_across_the_row_is_not_a_label() -> None:
    lines = [at("shipped", 59, 122, 139), at("16 Jun 2026", 1104, 122, 1220)]
    reading = reconcile(VisionFields(issue_date="2026-06-16"), lines)["issue_date"]
    assert (reading.status, reading.reason) == ("confirmed", None)


def test_a_vendor_name_printed_with_its_address_keeps_the_name() -> None:
    line = at(
        "Quillmore Office Goods — 77 Fennimore Street, Suite 4, Dayton, OH 45402", 60, 60, 800
    )
    read = VisionFields(vendor_name=line.text)
    reading = reconcile(read, [line])["vendor_name"]
    assert (reading.value, reading.status) == ("Quillmore Office Goods", "confirmed")


def test_a_web_address_is_not_a_vendor_name() -> None:
    reading = reconcile(
        VisionFields(vendor_name="ninefold.example"), [at("ninefold.example", 60, 60, 300)]
    )
    assert (reading := reading["vendor_name"]).reason == "looks like an address"


def test_only_the_nearest_line_above_can_be_a_label() -> None:
    boxes = [
        ("No. OFM-", (1079, 55, 1218, 87)),
        ("06421", (1122, 90, 1218, 121)),
        ("22 Sep 2026", (1100, 119, 1219, 148)),
    ]  # from a real muddled-02 page
    lines = [OcrLine(text=t, page=1, bbox=b, confidence=0.9) for t, b in boxes]
    reading = reconcile(VisionFields(issue_date="2026-09-22"), lines)["issue_date"]
    assert (reading.status, reading.reason) == ("confirmed", None)


@pytest.mark.parametrize("read", ["No.", "Inv No.", "Invoice #", "invoice number:"])
def test_a_label_read_as_the_invoice_number_is_not_a_number(read: str) -> None:
    assert normalize_invoice_number(read) is None


def test_a_total_ocr_reads_as_another_amount_is_a_disagreement() -> None:
    fields = reconcile(VisionFields(total=1083.69), LINES)  # OCR: Total (USD) $1,083.60
    total = fields["total_cents"]
    assert (total.status, total.reason) == ("unconfirmed", "readers disagree")
    assert total.value == 108369
    assert total.ocr_value == 108360
    assert total.evidence is not None and total.evidence.bbox == (100, 160, 400, 180)


def test_an_amount_labelled_for_another_field_is_not_a_disagreement() -> None:
    fields = reconcile(VisionFields(total=999.00), LINES)
    subtotal_only = reconcile(VisionFields(subtotal=999.00), LINES[:-1])
    assert fields["total_cents"].ocr_value == 108360
    assert subtotal_only["subtotal_cents"].reason == "readers disagree"
    assert subtotal_only["subtotal_cents"].ocr_value == 101755
    assert reconcile(VisionFields(total=999.00), LINES[:-1])["total_cents"].reason == (
        "not read by OCR"
    )


@pytest.mark.parametrize(
    "printed", ["Larchmere Bookkeeping Co", "New Larchmere Bookkeeping", "Larchmere Bookkeepings"]
)
def test_a_vendor_name_inside_a_longer_name_is_not_confirmed(printed: str) -> None:
    reading = reconcile(VisionFields(vendor_name="Larchmere Bookkeeping"), [line(printed, 10)])
    vendor = reading["vendor_name"]
    assert (vendor.status, vendor.reason) == ("unconfirmed", "part of a longer line")
    assert vendor.evidence is not None  # the reviewer sees the line it came from
    assert vendor.evidence.quote == printed


def test_a_vendor_name_wrapped_onto_a_second_line_is_confirmed() -> None:
    lines = [at("Larchmere", 60, 60, 300), at("Bookkeeping", 60, 82, 300)]
    vendor = reconcile(VisionFields(vendor_name="Larchmere Bookkeeping"), lines)["vendor_name"]
    assert vendor.status == "confirmed"


def test_a_vendor_name_printed_alone_somewhere_is_confirmed_despite_a_longer_line() -> None:
    lines = [
        line("Thank you for choosing Larchmere Bookkeeping", 10),
        line("LARCHMERE  BOOKKEEPING", 300),
    ]
    vendor = reconcile(VisionFields(vendor_name="Larchmere Bookkeeping"), lines)["vendor_name"]
    assert vendor.status == "confirmed"


@pytest.mark.parametrize("label", ["Net due", "Total due", "Payment due", "Due"])
def test_a_due_label_before_an_amount_names_the_total(label: str) -> None:
    fields = reconcile(VisionFields(total=1318.61), [at(f"{label} $1,318.61", 700, 900, 1100)])
    assert fields["total_cents"].status == "confirmed"


@pytest.mark.parametrize("label", ["Net due", "Due", "Payment due"])
def test_a_due_label_before_a_date_still_names_the_due_date(label: str) -> None:
    fields = reconcile(
        VisionFields(due_date="2026-04-01"), [at(f"{label} 04/01/2026", 40, 80, 600)]
    )
    assert fields["due_date"].status == "confirmed"


def test_a_due_label_does_not_name_a_subtotal() -> None:
    fields = reconcile(VisionFields(subtotal=263.0), [at("Net due $263.00", 700, 900, 1100)])
    assert fields["subtotal_cents"].status == "unconfirmed"


def test_an_amount_after_a_due_date_is_not_taken_as_a_total_the_page_prints() -> None:
    # The page prints no total, so the model summed one up; the fee is not that total.
    fields = reconcile(
        VisionFields(total=263.0), [at("Due 04/01/2026, late fee $5.00", 40, 900, 900)]
    )
    assert fields["total_cents"].reason == "not read by OCR"
