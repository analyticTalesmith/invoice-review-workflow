"""The review workflow (ADR 0012): every money action goes through the S1 policy gate, a
pending review survives a restart, and corrections become labels.

Runs where LangGraph loads: the Linux container (ADR 0013). On Windows, Smart App Control
blocks one of LangGraph's native libraries, so this module is skipped there.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "langgraph.graph", reason="LangGraph runs in the container (ADR 0013)", exc_type=ImportError
)

from invoice_processing.autonomy import ActorIdentity, AuditLog, parse_policy_config  # noqa: E402
from invoice_processing.extraction import OcrLine  # noqa: E402
from invoice_processing.vendors import Vendor, load_vendors  # noqa: E402
from invoice_processing.vision import VisionFields, VisionTax  # noqa: E402
from invoice_processing.workflow import (  # noqa: E402
    AUDIT_LOG,
    VENDORS,
    CannotResume,
    NotAwaitingReview,
    RunStopped,
    StaleRequest,
    StaleVendors,
    Workflow,
    WorkflowSettings,
    payment_tool,
)
from test_recovery import FakeRegions, printed  # noqa: E402
from test_verdict import balanced_read, ocr_of  # noqa: E402

REVIEWER = "reviewer"
POLICY = json.loads(Path("config/autonomy.json").read_text(encoding="utf-8"))
SETTINGS = WorkflowSettings(known_vendors=frozenset({"Ninefold IT Support"}))


class FakeReader:
    """Returns a prepared reading for each page and counts how often it was asked."""

    def __init__(self) -> None:
        self.pages: dict[str, tuple[VisionFields, list[OcrLine]]] = {}
        self.calls = 0

    def add(self, path: Path, read: VisionFields, lines: list[OcrLine] | None = None) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(read.model_dump_json().encode())  # distinct bytes per reading
        self.pages[str(path)] = (read, ocr_of(read) if lines is None else lines)
        return path

    def read(self, path: Path) -> tuple[VisionFields, list[OcrLine]]:
        self.calls += 1
        return self.pages[str(path)]


def workflow(
    tmp_path: Path,
    reader: FakeReader,
    reviewers: list[str] | None = None,
    pages_dir: Path | None = None,
    regions: FakeRegions | None = None,
    settings: WorkflowSettings = SETTINGS,
) -> Workflow:
    policy = POLICY | {"reviewers": [REVIEWER] if reviewers is None else reviewers}
    return Workflow(
        tmp_path / "workbench",
        reader,
        parse_policy_config(policy),
        identity=lambda: ActorIdentity(REVIEWER, True),
        settings=settings,
        pages_dir=tmp_path if pages_dir is None else pages_dir,
        regions=FakeRegions() if regions is None else regions,
    )


RECEIVED = date(2026, 3, 9)


def seen(flow: Workflow, invoice_id: str) -> str:
    """The request the reviewer is looking at."""
    request_id = flow.status(invoice_id).request_id
    assert request_id is not None
    return request_id


def test_a_clean_invoice_waits_for_the_reviewer_then_is_approved(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    page = reader.add(tmp_path / "inv-1.png", balanced_read())

    waiting = flow.submit(page, RECEIVED)
    assert (waiting.status, waiting.verdict, waiting.tool) == (
        "awaiting_review",
        "accept",
        "auto_approve_clean",
    )
    assert [item.invoice_id for item in flow.clean()] == ["inv-1"]

    done = flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1"))
    assert done.status == "approved_for_payment"
    assert flow.clean() == []
    assert flow.gate_metrics("auto_approve_clean").approval_rate == 1.0


def test_the_same_file_twice_is_read_once(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    page = reader.add(tmp_path / "inv-1.png", balanced_read())
    copy = tmp_path / "copy-of-inv-1.png"
    copy.write_bytes(page.read_bytes())
    reader.pages[str(copy)] = reader.pages[str(page)]

    flow.submit(page, RECEIVED)
    again = flow.submit(copy, RECEIVED)
    assert (again.status, again.invoice_id) == ("already_received", "inv-1")
    assert reader.calls == 1
    assert len(flow.clean()) == 1


def test_a_rejected_invoice_is_held_and_nothing_is_approved(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    held = flow.decide("inv-1", approve=False, request_id=seen(flow, "inv-1"))
    assert held.status == "held"
    assert flow.gate_metrics().approval_rate == 0.0


def test_a_double_bill_is_flagged_and_needs_the_duplicate_override(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1"))
    rebill = balanced_read(invoice_number="NF01190", issue_date="2026-03-05")
    second = flow.submit(reader.add(tmp_path / "inv-2.png", rebill), RECEIVED)
    assert (second.verdict, second.tool) == ("flag", "override_duplicate_flag")
    assert second.failures == ["double_billing"]
    assert second.related == {"double_billing": "inv-1"}
    assert flow.decide("inv-2", approve=False, request_id=seen(flow, "inv-2")).status == "held"


def test_a_reviewer_correction_is_a_label_and_a_new_approval(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    read = balanced_read(total=268.0)  # misread; OCR did not print it, so it is unconfirmed
    lines = [line for line in ocr_of(read) if not line.text.startswith("Total")]
    first = flow.submit(reader.add(tmp_path / "inv-1.png", read, lines), RECEIVED)
    assert first.verdict == "flag"  # no total printed where OCR can see it

    corrected = flow.correct("inv-1", {"total_cents": 26_300}, request_id=seen(flow, "inv-1"))
    assert (corrected.status, corrected.verdict) == ("awaiting_review", "accept")
    # A corrected page never takes the auto-approval route: saving is not approving.
    assert corrected.tool == "approve_for_payment"
    assert corrected.request_id != first.request_id
    assert flow.labels("inv-1") == [{"field": "total_cents", "read": 26_800, "corrected": 26_300}]

    done = flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1"))
    assert done.status == "approved_for_payment"


def test_a_correction_to_an_unknown_field_is_refused(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    with pytest.raises(ValueError, match="cannot be corrected"):
        flow.correct("inv-1", {"line_items": []}, request_id=seen(flow, "inv-1"))


def test_a_pending_review_survives_a_restart(tmp_path: Path) -> None:
    reader = FakeReader()
    workflow(tmp_path, reader).submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    restarted = workflow(tmp_path, reader)
    assert [item.invoice_id for item in restarted.clean()] == ["inv-1"]
    assert (
        restarted.decide("inv-1", approve=True, request_id=seen(restarted, "inv-1")).status
        == "approved_for_payment"
    )
    assert reader.calls == 1


def test_without_a_trusted_reviewer_payment_stays_blocked(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader, reviewers=[])
    blocked = flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    assert (blocked.status, blocked.reason) == ("blocked", "not_enough_trusted_reviewers")
    assert flow.queue() == []


def test_a_decided_invoice_cannot_be_decided_again(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    flow.decide("inv-1", approve=False, request_id=seen(flow, "inv-1"))
    with pytest.raises(ValueError, match="not awaiting review"):
        flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1"))


def decision(**changes: Any) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "verdict": "accept",
        "failures": [],
        "confidence": 0.99,
        "disagreements": {},
        "total_cents": 26_300,
        "vendor_known": True,
    }
    return facts | changes


@pytest.mark.parametrize(
    ("changes", "tool"),
    [
        ({}, "auto_approve_clean"),
        ({"verdict": "review"}, "approve_for_payment"),
        ({"vendor_known": False}, "approve_for_payment"),
        ({"confidence": 0.9}, "auto_approve_clean"),  # shown, never a gate (ADR 0019)
        (
            {"verdict": "review", "suspected": {"double_billing": "inv-1"}},
            "override_duplicate_flag",
        ),
        (
            {"verdict": "review", "suspected": {"recurring_two_in_period": "inv-1"}},
            "resolve_history_flag",
        ),
        ({"disagreements": {"total_cents": [1, 2]}}, "approve_for_payment"),
        ({"total_cents": 150_000}, "approve_for_payment"),
        ({"total_cents": None, "verdict": "review"}, "approve_for_payment"),
        ({"total_cents": 1_000_000}, "approve_large_payment"),
        ({"verdict": "flag", "failures": ["recurring_amount_change"]}, "resolve_history_flag"),
        (
            {"verdict": "flag", "failures": ["duplicate_copy"], "total_cents": 2_000_000},
            "override_duplicate_flag",
        ),
        ({"verdict": "flag", "failures": ["total_mismatch"]}, "approve_for_payment"),
    ],
)
def test_the_payment_tool_follows_the_riskiest_fact(changes: dict[str, Any], tool: str) -> None:
    assert payment_tool(decision(**changes), SETTINGS) == tool


def test_an_item_shows_each_key_field_with_where_ocr_saw_it(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    page = reader.add(tmp_path / "inv-1.png", balanced_read())
    flow.submit(page, RECEIVED)
    item = flow.item("inv-1")
    total = item["fields"]["total_cents"]
    assert (total["value"], total["status"]) == (26_300, "confirmed")
    assert total["bbox"] == [40, 220, 600, 240]  # the "Total" OCR line
    assert item["page_path"] == str(page)
    assert item["reading"]["invoice_number"] == "NF01114"


def test_an_item_marks_corrected_fields(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    flow.correct("inv-1", {"invoice_number": "NF01115"}, request_id=seen(flow, "inv-1"))
    field = flow.item("inv-1")["fields"]["invoice_number"]
    assert (field["value"], field["status"]) == ("NF01115", "corrected")


def test_intake_submits_a_folder_in_name_order_with_known_arrival_dates(tmp_path: Path) -> None:
    from invoice_processing.workflow import intake_folder

    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    inbox = tmp_path / "incoming"
    inbox.mkdir()
    reader.add(inbox / "inv-2.png", balanced_read(invoice_number="NF02000"))
    reader.add(inbox / "inv-1.png", balanced_read())
    (inbox / "inv-1.json").write_text('{"received_date": "2026-03-04"}', encoding="utf-8")
    (inbox / "notes.txt").write_text("not a page", encoding="utf-8")

    results = intake_folder(flow, inbox, today=RECEIVED)
    assert [r.invoice_id for r in results] == ["inv-1", "inv-2"]
    again = intake_folder(flow, inbox, today=RECEIVED)
    assert {r.status for r in again} == {"already_received"}


def test_a_mistyped_correction_is_refused_and_the_invoice_stays_decidable(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    request_id = seen(flow, "inv-1")
    for bad in ({"total_cents": "263.00"}, {"total_cents": True}, {"vendor_name": 7},
                {"issue_date": "March 2"}):  # fmt: skip
        with pytest.raises(ValueError):
            flow.correct("inv-1", bad, request_id=request_id)
    assert flow.item("inv-1")["status"]["request_id"] == request_id
    done = flow.decide("inv-1", approve=True, request_id=request_id)
    assert done.status == "approved_for_payment"


def test_a_decision_on_a_request_the_reviewer_did_not_see_is_refused(tmp_path: Path) -> None:
    from invoice_processing.workflow import StaleRequest

    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    shown = seen(flow, "inv-1")
    flow.correct("inv-1", {"invoice_number": "NF01115"}, request_id=shown)
    with pytest.raises(StaleRequest):
        flow.decide("inv-1", approve=True, request_id=shown)
    with pytest.raises(StaleRequest):
        flow.correct("inv-1", {"invoice_number": "NF01116"}, request_id=shown)
    assert flow.status("inv-1").status == "awaiting_review"


def test_two_different_files_with_one_name_both_arrive(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    first = flow.submit(reader.add(tmp_path / "a" / "scan.png", balanced_read()), RECEIVED)
    other = balanced_read(invoice_number="NF09999")
    second = flow.submit(reader.add(tmp_path / "b" / "scan.png", other), RECEIVED)
    assert first.invoice_id == "scan"
    assert second.invoice_id.startswith("scan-") and second.status == "awaiting_review"


def test_a_label_records_the_models_reading_not_an_earlier_correction(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    flow.correct("inv-1", {"invoice_number": "NF01115"},
                 request_id=seen(flow, "inv-1"))  # fmt: skip
    flow.correct("inv-1", {"invoice_number": "NF01116"},
                 request_id=seen(flow, "inv-1"))  # fmt: skip
    assert [label["read"] for label in flow.labels("inv-1")] == ["NF01114", "NF01114"]


def test_a_decision_by_someone_not_on_the_reviewer_list_changes_nothing(tmp_path: Path) -> None:
    reader = FakeReader()
    policy = POLICY | {"reviewers": ["someone-else"]}
    flow = Workflow(
        tmp_path / "workbench", reader, parse_policy_config(policy),
        identity=lambda: ActorIdentity(REVIEWER, True), settings=SETTINGS, pages_dir=tmp_path,
        regions=FakeRegions(),
    )  # fmt: skip
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    after = flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1"))
    assert after.status == "awaiting_review"


def test_pages_are_found_after_the_pages_folder_moves(tmp_path: Path) -> None:
    # Saved runs name a page relative to the pages folder, so the working data does not
    # depend on where that folder is mounted (in the container or on the host).
    reader = FakeReader()
    before = tmp_path / "mounted"
    flow = workflow(tmp_path, reader, pages_dir=before)
    flow.submit(reader.add(before / "inv-1.png", balanced_read()), RECEIVED)

    after = tmp_path / "moved"
    before.rename(after)
    reader.pages[str(after / "inv-1.png")] = reader.pages.pop(str(before / "inv-1.png"))
    moved = workflow(tmp_path, reader, pages_dir=after)
    assert moved.item("inv-1")["page_path"] == str(after / "inv-1.png")
    corrected = moved.correct(
        "inv-1", {"invoice_number": "NF01115"}, request_id=seen(moved, "inv-1")
    )
    assert corrected.status == "awaiting_review"


def test_a_page_outside_the_pages_folder_is_refused(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader, pages_dir=tmp_path / "pages")
    elsewhere = reader.add(tmp_path / "elsewhere" / "inv-1.png", balanced_read())
    with pytest.raises(ValueError, match="pages folder"):
        flow.submit(elsewhere, RECEIVED)


def test_a_misread_vendor_is_recovered_without_a_person_but_still_waits_for_approval(
    tmp_path: Path,
) -> None:
    reader = FakeReader()
    page = balanced_read()  # prints the known vendor's name
    misread = page.model_copy(update={"vendor_name": "Ninefold IT Suport"})
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", misread, ocr_of(page)), RECEIVED)
    status = flow.status("inv-1")
    assert (status.status, status.verdict) == ("awaiting_review", "accept")
    # Small, known and confident, but re-read by the machine: never the auto-approval route.
    assert status.tool == "approve_for_payment"
    item = flow.item("inv-1")
    assert item["recovery"]["resolved"]
    assert [step["tool"] for step in item["recovery"]["steps"]] == ["vendor_lookup"]
    assert item["reading"]["vendor_name"] == "Ninefold IT Support"
    # The reviewer sees what the page was before, and what the re-read changed.
    recovery = item["recovery"]
    assert recovery["before"] == {"verdict": "review", "failures": []}
    assert recovery["changes"] == [
        {"field": "vendor_name", "before": "Ninefold IT Suport", "after": "Ninefold IT Support"}
    ]
    # The audit record binds the adopted reading, and the state points at it.
    adopted = json.dumps(item["reading"], sort_keys=True).encode()
    assert recovery["reading_sha256"] == hashlib.sha256(adopted).hexdigest()
    assert flow._gate.status(recovery["request_id"]).status == "executed"  # pyright: ignore[reportPrivateUsage]


def test_a_recovery_the_gate_refuses_leaves_the_page_for_the_reviewer(tmp_path: Path) -> None:
    reader = FakeReader()
    page = balanced_read()
    misread = page.model_copy(update={"vendor_name": "Ninefold IT Suport"})
    tools = {k: v for k, v in POLICY["tools"].items() if k != "recover_reading"}
    flow = Workflow(
        tmp_path / "workbench", reader,
        parse_policy_config(POLICY | {"reviewers": [REVIEWER], "tools": tools}),
        identity=lambda: ActorIdentity(REVIEWER, True), settings=SETTINGS, pages_dir=tmp_path,
        regions=FakeRegions(),
    )  # fmt: skip
    flow.submit(reader.add(tmp_path / "inv-1.png", misread, ocr_of(page)), RECEIVED)
    assert flow.status("inv-1").verdict == "review"
    item = flow.item("inv-1")
    assert not item["recovery"]["resolved"]
    assert item["recovery"]["blocked"]
    assert item["reading"]["vendor_name"] == "Ninefold IT Suport"


def test_a_page_recovery_cannot_fix_reaches_the_reviewer_with_what_was_tried(
    tmp_path: Path,
) -> None:
    reader = FakeReader()
    read = balanced_read(vendor_name="Ninefold Data Systems")  # printed, but not known
    regions = FakeRegions()
    flow = workflow(tmp_path, reader, regions=regions)
    lines = [line for line in ocr_of(read) if not line.text.startswith("Ninefold")]
    flow.submit(reader.add(tmp_path / "inv-1.png", read, lines), RECEIVED)
    assert flow.status("inv-1").verdict == "review"
    recovery = flow.item("inv-1")["recovery"]
    assert not recovery["resolved"]
    assert [step["tool"] for step in recovery["steps"]] == ["vendor_lookup", "reread_field"]
    calls = len(regions.calls)
    # A reviewer's correction is checked again, but recovery does not run a second time.
    flow.correct("inv-1", {"vendor_name": "Ninefold Data Systems"}, request_id=seen(flow, "inv-1"))
    assert len(regions.calls) == calls


# ------------------------------------------------------------------ return to vendor (ADR 0015)

WRONG_TAX = {"taxes": [VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=16.25)],
             "total": 266.25}  # fmt: skip  # 6.5% of the $200.00 taxed is $13.00
REASON = "Sales tax is $16.25; 6.5% of the $200.00 taxed is $13.00. Please reissue."


def returned_invoice(tmp_path: Path) -> tuple[Workflow, FakeReader]:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    assert flow.status("inv-1").failures == ["tax_category_unclear"]  # or a misread mark
    flow.return_to_vendor("inv-1", reason=REASON, request_id=seen(flow, "inv-1"))
    return flow, reader


def test_an_invoice_with_a_real_error_is_returned_to_the_vendor(tmp_path: Path) -> None:
    flow, _ = returned_invoice(tmp_path)
    status = flow.status("inv-1")
    assert status.status == "returned_to_vendor"
    assert flow._gate.status(status.request_id or "").status == "rejected"  # pyright: ignore[reportPrivateUsage]  # never paid
    item = flow.item("inv-1")
    assert item["returned"]["reason"] == REASON
    assert flow._gate.status(item["returned"]["request_id"]).status == "executed"  # pyright: ignore[reportPrivateUsage]
    assert [s.invoice_id for s in flow.returned()] == ["inv-1"]
    assert flow.queue() == []


def test_a_return_needs_a_reason_and_keeps_no_card_number(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    with pytest.raises(ValueError, match="reason"):
        flow.return_to_vendor("inv-1", reason="  ", request_id=seen(flow, "inv-1"))
    assert flow.status("inv-1").status == "awaiting_review"
    flow.return_to_vendor(
        "inv-1", reason="Paid by card 4111 1111 1111 1111\x07 twice", request_id=seen(flow, "inv-1")
    )
    reason = flow.item("inv-1")["returned"]["reason"]
    assert "4111 1111 1111 1111" not in reason and "\x07" not in reason


def test_a_reissue_under_the_same_number_is_linked_not_flagged(tmp_path: Path) -> None:
    flow, reader = returned_invoice(tmp_path)
    fixed = balanced_read(issue_date="2026-03-05")  # same number, tax corrected
    flow.submit(reader.add(tmp_path / "inv-2.png", fixed), RECEIVED)
    status = flow.status("inv-2")
    assert (status.verdict, status.failures) == ("accept", [])
    item = flow.item("inv-2")
    assert item["replaces"] == {"invoice_id": "inv-1", "reason": REASON}


def test_the_returned_invoice_sent_again_unchanged_is_flagged(tmp_path: Path) -> None:
    flow, reader = returned_invoice(tmp_path)
    again = reader.add(tmp_path / "inv-2.png", balanced_read(**WRONG_TAX))
    again.write_bytes(again.read_bytes() + b" ")  # scanned again: another file, same invoice
    flow.submit(again, RECEIVED)
    status = flow.status("inv-2")
    assert "returned_copy" in status.failures
    assert status.related["returned_copy"] == "inv-1"
    assert status.tool == "override_duplicate_flag"


def test_a_page_whose_printed_amounts_do_not_add_up_is_called_wrong(tmp_path: Path) -> None:
    from test_recovery import printed

    reader = FakeReader()
    wrong = balanced_read(total=273.0)  # 250 + 13 is 263
    flow = workflow(tmp_path, reader, regions=FakeRegions(vision=wrong))
    flow.submit(reader.add(tmp_path / "inv-1.png", wrong, printed(wrong)), RECEIVED)
    recovery = flow.item("inv-1")["recovery"]
    assert not recovery["resolved"] and recovery["printed_error"]


# The clean lane and seeding (ADR 0016).


def two_clean(tmp_path: Path) -> tuple[Workflow, FakeReader]:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    other = balanced_read(invoice_number="NF01190", subtotal=350.0, total=369.5,
                          taxes=[VisionTax(label="Sales tax (6.5%)", rate_percent=6.5,
                                           amount=19.5)])  # fmt: skip
    other.line_items[0] = other.line_items[0].model_copy(update={"qty": 3, "amount": 300.0})
    flow.submit(reader.add(tmp_path / "inv-2.png", other), RECEIVED)
    return flow, reader


def shown(flow: Workflow) -> dict[str, str]:
    """The clean list as the reviewer sees it: each invoice and its request."""
    return {item.invoice_id: seen(flow, item.invoice_id) for item in flow.clean()}


def test_clean_invoices_wait_in_their_own_list_not_the_review_queue(tmp_path: Path) -> None:
    flow, reader = two_clean(tmp_path)
    flow.submit(reader.add(tmp_path / "inv-3.png", balanced_read(**WRONG_TAX)), RECEIVED)
    assert [item.invoice_id for item in flow.clean()] == ["inv-1", "inv-2"]
    assert [item.invoice_id for item in flow.queue()] == ["inv-3"]


def test_approving_the_clean_list_approves_each_invoice_through_the_gate(tmp_path: Path) -> None:
    flow, _ = two_clean(tmp_path)
    results = flow.approve_batch(shown(flow))
    assert [(r.invoice_id, r.status) for r in results] == [
        ("inv-1", "approved_for_payment"),
        ("inv-2", "approved_for_payment"),
    ]
    assert flow.clean() == []
    assert flow.gate_metrics("auto_approve_clean").decided == 2


def test_an_invoice_taken_out_of_the_clean_list_gets_the_full_review(tmp_path: Path) -> None:
    flow, _ = two_clean(tmp_path)
    flow.take_out("inv-2", request_id=seen(flow, "inv-2"))
    assert [item.invoice_id for item in flow.clean()] == ["inv-1"]
    assert [item.invoice_id for item in flow.queue()] == ["inv-2"]
    flow.approve_batch(shown(flow))
    assert flow.status("inv-2").status == "awaiting_review"


def test_a_batch_with_a_stale_or_moved_invoice_approves_nothing(tmp_path: Path) -> None:
    flow, _ = two_clean(tmp_path)
    batch = shown(flow)
    flow.take_out("inv-2", request_id=batch["inv-2"])
    with pytest.raises(ValueError, match="inv-2"):
        flow.approve_batch(batch)
    assert flow.status("inv-1").status == "awaiting_review"
    with pytest.raises(StaleRequest):
        flow.approve_batch({"inv-1": "not-the-request-shown"})


def test_a_planted_invoice_looks_like_any_other_in_the_clean_list(tmp_path: Path) -> None:
    flow, reader = two_clean(tmp_path)
    planted = flow.plant(reader.add(tmp_path / "seed-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    assert planted.status == "awaiting_review"
    assert [item.invoice_id for item in flow.clean()] == ["inv-1", "inv-2", "seed-1"]
    assert flow.status("seed-1").tool == "auto_approve_clean"


def test_a_planted_invoice_approved_in_the_batch_is_a_miss_and_never_approved(
    tmp_path: Path,
) -> None:
    flow, reader = two_clean(tmp_path)
    flow.plant(reader.add(tmp_path / "seed-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    flow.approve_batch(shown(flow))
    missed = flow.status("seed-1")
    assert (missed.status, missed.reason) == ("seeded", "missed")
    metrics = flow.gate_metrics("auto_approve_clean")
    assert (metrics.seeded_decided, metrics.seeded_catch_rate) == (1, 0.0)
    assert metrics.decided == 2  # the planted item is not counted as a real decision


def test_a_planted_invoice_taken_out_and_held_is_caught(tmp_path: Path) -> None:
    flow, reader = two_clean(tmp_path)
    flow.plant(reader.add(tmp_path / "seed-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    flow.take_out("seed-1", request_id=seen(flow, "seed-1"))
    caught = flow.decide("seed-1", approve=False, request_id=seen(flow, "seed-1"))
    assert (caught.status, caught.reason) == ("seeded", "caught")
    assert flow.gate_metrics("auto_approve_clean").seeded_catch_rate == 1.0


def test_a_planted_invoice_returned_to_the_vendor_is_caught_and_not_recorded(
    tmp_path: Path,
) -> None:
    flow, reader = two_clean(tmp_path)
    flow.plant(reader.add(tmp_path / "seed-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    flow.take_out("seed-1", request_id=seen(flow, "seed-1"))
    caught = flow.return_to_vendor("seed-1", reason=REASON, request_id=seen(flow, "seed-1"))
    assert (caught.status, caught.reason) == ("seeded", "caught")
    assert flow.returned() == []


def test_a_planted_invoice_never_enters_the_ledger(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.plant(reader.add(tmp_path / "seed-1.png", balanced_read()), RECEIVED)
    real = balanced_read(due_date="2026-04-02")  # same number and amounts, another file
    assert flow.submit(reader.add(tmp_path / "inv-1.png", real), RECEIVED).failures == []


def test_a_workbench_from_before_the_clean_list_places_waiting_invoices_by_route(
    tmp_path: Path,
) -> None:
    import sqlite3

    state = tmp_path / "workbench"
    state.mkdir()
    old = sqlite3.connect(state / "workflow.sqlite")
    old.executescript(
        "CREATE TABLE invoices (seq INTEGER PRIMARY KEY AUTOINCREMENT,"
        " invoice_id TEXT NOT NULL UNIQUE, file_sha256 TEXT NOT NULL UNIQUE,"
        " received_date TEXT NOT NULL, status TEXT NOT NULL, verdict TEXT, tool TEXT,"
        " request_id TEXT, reason TEXT, decision TEXT);"
        "INSERT INTO invoices (invoice_id, file_sha256, received_date, status, tool) VALUES"
        " ('inv-1', 'a', '2026-03-09', 'awaiting_review', 'auto_approve_clean'),"
        " ('inv-2', 'b', '2026-03-09', 'awaiting_review', 'approve_for_payment');"
    )
    old.commit()
    old.close()
    flow = workflow(tmp_path, FakeReader())
    assert [item.invoice_id for item in flow.clean()] == ["inv-1"]
    assert [item.invoice_id for item in flow.queue()] == ["inv-2"]


def test_correcting_a_planted_invoice_is_a_catch_and_ends_it(tmp_path: Path) -> None:
    flow, reader = two_clean(tmp_path)
    flow.plant(reader.add(tmp_path / "seed-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    caught = flow.correct("seed-1", {"total_cents": 26_300}, request_id=seen(flow, "seed-1"))
    assert (caught.status, caught.reason) == ("seeded", "caught")
    assert flow.labels("seed-1") == []  # a planted page is no training label
    assert [item.invoice_id for item in flow.clean()] == ["inv-1", "inv-2"]
    metrics = flow.gate_metrics("auto_approve_clean")
    assert (metrics.seeded_decided, metrics.seeded_catch_rate) == (1, 1.0)


# Runbook A.7: a run that stopped partway resumes when the intake runs again.


class CrashingReader(FakeReader):
    """Fails on its first read, as a vision server that went away would."""

    def read(self, path: Path) -> tuple[VisionFields, list[OcrLine]]:
        if self.calls == 0:
            self.calls += 1
            raise ConnectionError("vision model unavailable")
        return super().read(path)


def test_a_run_that_stopped_partway_resumes_when_the_page_is_sent_again(
    tmp_path: Path,
) -> None:
    reader = CrashingReader()
    flow = workflow(tmp_path, reader)
    page = reader.add(tmp_path / "inv-1.png", balanced_read())
    with pytest.raises(RunStopped) as stopped:
        flow.submit(page, RECEIVED)
    assert isinstance(stopped.value.__cause__, ConnectionError)
    assert flow.status("inv-1").status == "received"  # stuck: read but never routed
    assert [s.invoice_id for s in flow.backlog()["stuck"]] == ["inv-1"]

    resumed = flow.submit(page, RECEIVED)
    assert (resumed.invoice_id, resumed.status) == ("inv-1", "awaiting_review")
    assert flow.backlog()["stuck"] == []


def test_the_backlog_counts_each_list_and_its_oldest_arrival(tmp_path: Path) -> None:
    flow, reader = two_clean(tmp_path)
    flow.submit(reader.add(tmp_path / "inv-3.png", balanced_read(**WRONG_TAX)), date(2026, 3, 2))
    backlog = flow.backlog()
    assert [s.invoice_id for s in backlog["clean"]] == ["inv-1", "inv-2"]
    assert [s.invoice_id for s in backlog["review"]] == ["inv-3"]
    assert flow.oldest_arrival("review") == "2026-03-02"
    assert flow.oldest_arrival("stuck") is None


def test_a_vendor_name_printed_in_capitals_is_a_known_vendor_for_the_clean_list(
    tmp_path: Path,
) -> None:
    # Some layouts print the name in capitals; the unknown_vendor check already matches
    # without case, and routing must agree with it (found in the 50-invoice batch).
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    shouted = balanced_read(vendor_name="NINEFOLD IT SUPPORT")
    flow.submit(reader.add(tmp_path / "inv-1.png", shouted), RECEIVED)
    assert flow.status("inv-1").verdict == "accept"
    assert [item.invoice_id for item in flow.clean()] == ["inv-1"]


# A history match on a value OCR did not confirm (ADR 0010): told, but not a flag.


def unconfirmed_rebill(flow: Workflow, reader: FakeReader, tmp_path: Path) -> None:
    """inv-1, then the same charge again as inv-2 with an issue date OCR cannot find."""
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    rebill = balanced_read(invoice_number="NF01190", issue_date="2026-03-05")
    lines = [line for line in ocr_of(rebill) if not line.text.startswith("Date ")]
    flow.submit(reader.add(tmp_path / "inv-2.png", rebill, lines), RECEIVED)


def test_a_possible_double_bill_reaches_the_reviewer_and_needs_the_override(
    tmp_path: Path,
) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    unconfirmed_rebill(flow, reader, tmp_path)
    status = flow.status("inv-2")
    assert (status.verdict, status.failures) == ("review", [])  # still not a hard flag
    assert status.suspected == {"double_billing": "inv-1"}
    assert status.tool == "override_duplicate_flag"


# A page that fails, and a decision whose result could not be saved.


class OneBadPage(FakeReader):
    """Fails on one page every time, until it is mended."""

    broken = True

    def read(self, path: Path) -> tuple[VisionFields, list[OcrLine]]:
        if self.broken and path.name == "inv-1.png":
            raise ConnectionError("vision model unavailable")
        return super().read(path)


def test_one_failing_page_does_not_stop_the_intake(tmp_path: Path) -> None:
    from invoice_processing.workflow import intake_folder

    reader = OneBadPage()
    flow = workflow(tmp_path, reader)
    inbox = tmp_path / "incoming"
    reader.add(inbox / "inv-1.png", balanced_read())
    reader.add(inbox / "inv-2.png", balanced_read(invoice_number="NF02000"))
    results = intake_folder(flow, inbox, today=RECEIVED)
    assert [(r.invoice_id, r.status, r.reason) for r in results] == [
        ("inv-1", "failed", "ConnectionError"),
        ("inv-2", "awaiting_review", None),
    ]
    [stuck] = flow.backlog()["stuck"]
    assert (stuck.invoice_id, stuck.reason) == ("inv-1", "ConnectionError")

    reader.broken = False
    assert flow.resume("inv-1").status == "awaiting_review"
    assert flow.status("inv-1").reason is None
    assert flow.backlog()["stuck"] == []


def test_a_page_with_an_unreadable_date_file_does_not_stop_the_intake(tmp_path: Path) -> None:
    from invoice_processing.workflow import intake_folder

    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    inbox = tmp_path / "incoming"
    reader.add(inbox / "inv-1.png", balanced_read())
    (inbox / "inv-1.json").write_text("not json", encoding="utf-8")
    reader.add(inbox / "inv-2.png", balanced_read(invoice_number="NF02000"))
    results = intake_folder(flow, inbox, today=RECEIVED)
    assert [(r.invoice_id, r.status) for r in results] == [
        ("inv-1", "failed"),
        ("inv-2", "awaiting_review"),
    ]


def test_a_page_that_may_still_be_being_read_is_not_resumed_by_the_reviewer(
    tmp_path: Path,
) -> None:
    # An intake in another process shows as received, and claims its page, until it is routed.
    flow = workflow(tmp_path, FakeReader())
    flow._store.add("inv-1", "a", "2026-03-09", seeded=False, path="inv-1.png")  # pyright: ignore[reportPrivateUsage]
    intake = workflow(tmp_path, FakeReader())
    with intake._claim("a"):  # pyright: ignore[reportPrivateUsage]
        assert [s.invoice_id for s in flow.backlog()["stuck"]] == ["inv-1"]
        assert not flow.can_resume("inv-1")
        with pytest.raises(CannotResume, match="being worked on"):
            flow.resume("inv-1")
    assert flow.can_resume("inv-1")


def fail_to_save(flow: Workflow, monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    """The next write of ``status`` fails, as a full disk or a locked file would."""
    import sqlite3

    store = flow._store  # pyright: ignore[reportPrivateUsage]
    update, failed = store.update, False

    def flaky(invoice_id: str, **columns: Any) -> None:
        nonlocal failed
        if columns.get("status") == status and not failed:
            failed = True
            raise sqlite3.OperationalError("disk is full")
        update(invoice_id, **columns)

    monkeypatch.setattr(store, "update", flaky)


def events(tmp_path: Path, request_id: str | None) -> list[str]:
    from invoice_processing.autonomy import AuditLog

    log = AuditLog(tmp_path / "workbench" / "audit" / "audit.sqlite")
    return [e.event for e in log.events() if e.request_id == request_id]


def test_an_approval_that_could_not_be_saved_is_visible_and_can_be_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, _ = two_clean(tmp_path)
    request_id = seen(flow, "inv-1")
    fail_to_save(flow, monkeypatch, "approved_for_payment")
    with pytest.raises(RunStopped):
        flow.decide("inv-1", approve=True, request_id=request_id)
    # It leaves the list it can no longer be decided from, and shows as stopped.
    assert [s.invoice_id for s in flow.clean()] == ["inv-2"]
    assert [s.invoice_id for s in flow.backlog()["stuck"]] == ["inv-1"]
    # The approval stands: a second decision is refused, not silently ignored.
    with pytest.raises(NotAwaitingReview, match="already decided"):
        flow.decide("inv-1", approve=False, request_id=request_id)

    assert flow.resume("inv-1").status == "approved_for_payment"
    assert flow.backlog()["stuck"] == []
    log = events(tmp_path, request_id)
    assert log.count("executed") == 1  # the action was granted once
    assert "execution_finished" in log
    with pytest.raises(CannotResume):
        flow.resume("inv-1")


def test_a_hold_that_could_not_be_saved_is_finished_as_a_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, _ = two_clean(tmp_path)
    fail_to_save(flow, monkeypatch, "held")
    with pytest.raises(RunStopped):
        flow.decide("inv-1", approve=False, request_id=seen(flow, "inv-1"))
    assert flow.resume("inv-1").status == "held"


def test_a_return_that_could_not_be_saved_is_finished_as_a_return(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, _ = two_clean(tmp_path)
    fail_to_save(flow, monkeypatch, "returned_to_vendor")
    with pytest.raises(RunStopped):
        flow.return_to_vendor("inv-1", reason=REASON, request_id=seen(flow, "inv-1"))
    assert flow.resume("inv-1").status == "returned_to_vendor"
    assert flow.item("inv-1")["returned"]["reason"] == REASON


def test_a_decision_stuck_by_the_earlier_version_can_be_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # That version, retried, put the run back at the review step with its approval used up.
    flow, _ = two_clean(tmp_path)
    row = flow._store.row("inv-1")  # pyright: ignore[reportPrivateUsage]
    fail_to_save(flow, monkeypatch, "approved_for_payment")
    with pytest.raises(RunStopped):
        flow.decide("inv-1", approve=True, request_id=row["request_id"])
    thread = flow._thread(row["file_sha256"])  # pyright: ignore[reportPrivateUsage]
    flow._graph.update_state(thread, {"status": "pending"}, as_node="apply")  # pyright: ignore[reportPrivateUsage]
    flow._graph.invoke(None, thread)  # pyright: ignore[reportPrivateUsage]
    assert flow._graph.get_state(thread).next == ("await_review",)  # pyright: ignore[reportPrivateUsage]
    assert flow.resume("inv-1").status == "approved_for_payment"


def test_finishing_a_correction_records_its_labels_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow, _ = two_clean(tmp_path)
    store = flow._store  # pyright: ignore[reportPrivateUsage]
    add_label, calls = store.add_label, 0

    def second_fails(*label: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("disk is full")
        add_label(*label)

    monkeypatch.setattr(store, "add_label", second_fails)
    changes = {"invoice_number": "NF01115", "due_date": "2026-04-02"}
    with pytest.raises(RunStopped):
        flow.correct("inv-1", changes, request_id=seen(flow, "inv-1"))
    assert flow.resume("inv-1").status == "awaiting_review"
    assert [label["field"] for label in flow.labels("inv-1")] == ["invoice_number", "due_date"]


def test_a_blocked_invoice_is_listed_with_its_reason(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader, reviewers=[])
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    [blocked] = flow.backlog()["blocked"]
    assert (blocked.invoice_id, blocked.reason) == ("inv-1", "not_enough_trusted_reviewers")


def test_verify_checks_the_workflows_own_audit_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sqlite3

    from invoice_processing.review_server import main

    monkeypatch.setenv("WORKBENCH_DIR", str(tmp_path / "workbench"))
    assert main(["verify"]) == 1  # no log is not an intact log
    assert not (tmp_path / "workbench").exists()

    two_clean(tmp_path)
    assert main(["verify"]) == 0
    assert "intact" in capsys.readouterr().out

    log = sqlite3.connect(tmp_path / "workbench" / "audit" / "audit.sqlite")
    log.execute("DROP TRIGGER audit_events_no_update")
    log.execute("UPDATE audit_events SET tool = 'approve_for_payment' WHERE seq = 1")
    log.commit()
    log.close()
    assert main(["verify"]) == 1
    assert "BROKEN" in capsys.readouterr().out


def deposit_page(reader: FakeReader, tmp_path: Path) -> Path:
    """A balanced invoice that also prints a deposit already paid."""
    read = balanced_read()
    deposit = OcrLine("Deposit received -$78.90", 1, (40, 500, 600, 520), 0.95)
    return reader.add(tmp_path / "inv-1.png", read, [*ocr_of(read), deposit])


def test_an_invoice_with_an_unused_amount_is_kept_off_the_clean_list(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    waiting = flow.submit(deposit_page(reader, tmp_path), RECEIVED)
    assert (waiting.verdict, waiting.tool) == ("review", "approve_for_payment")
    assert flow.clean() == []
    [unused] = flow.item("inv-1")["decision"]["unused_amounts"]
    assert (unused["cents"], unused["text"]) == (-7890, "Deposit received -$78.90")


def misread_mark(tmp_path: Path, reader: FakeReader) -> Workflow:
    """The page marks "Training" exempt; the model read it as taxed, so the tax does not fit."""
    lines = balanced_read().line_items
    read = balanced_read(
        line_items=[lines[0], lines[1].model_copy(update={"tax_category": "standard"})]
    )
    flow = workflow(tmp_path, reader)
    first = flow.submit(reader.add(tmp_path / "inv-1.png", read), RECEIVED)
    assert (first.verdict, first.failures) == ("review", ["tax_category_unclear"])
    return flow


def test_a_reviewer_corrects_a_misread_tax_mark_and_the_checks_pass(tmp_path: Path) -> None:
    flow = misread_mark(tmp_path, FakeReader())
    fixed = flow.correct(
        "inv-1", {"line_items.1.tax_category": "exempt"}, request_id=seen(flow, "inv-1")
    )
    assert (fixed.verdict, fixed.failures, fixed.tool) == ("accept", [], "approve_for_payment")
    assert flow.labels("inv-1") == [
        {"field": "line_items.1.tax_category", "read": "standard", "corrected": "exempt"}
    ]
    item = flow.item("inv-1")
    assert item["reading"]["line_items"][1]["tax_category"] == "exempt"
    assert item["corrected"] == ["line_items.1.tax_category"]


def test_a_reviewer_corrects_a_lines_quantity_price_and_amount(tmp_path: Path) -> None:
    lines = balanced_read().line_items
    wrong = lines[0].model_copy(update={"qty": 7, "unit_price": 10.0, "amount": 20.0})
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    read = balanced_read(line_items=[wrong, lines[1]])
    first = flow.submit(reader.add(tmp_path / "inv-1.png", read), RECEIVED)
    assert first.verdict == "flag"
    fixed = flow.correct(
        "inv-1",
        {
            "line_items.0.qty": 2,
            "line_items.0.unit_price_cents": 10_000,
            "line_items.0.amount_cents": 20_000,
        },
        request_id=seen(flow, "inv-1"),
    )
    assert (fixed.verdict, fixed.failures) == ("accept", [])
    assert {label["field"]: label["read"] for label in flow.labels("inv-1")} == {
        "line_items.0.qty": 7,
        "line_items.0.unit_price_cents": 1_000,
        "line_items.0.amount_cents": 2_000,
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"line_items.2.qty": 1},  # the page has two lines
        {"line_items.0.tax_category": "free"},
        {"line_items.0.tax_category": None},
        {"line_items.0.qty": "2"},
        {"line_items.0.qty": True},
        {"line_items.0.amount_cents": 20.5},
        {"line_items.0.colour": "red"},
        {"line_items.-1.qty": 1},
    ],
)
def test_a_line_correction_the_checks_cannot_use_is_refused(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    flow = misread_mark(tmp_path, FakeReader())
    shown = seen(flow, "inv-1")
    with pytest.raises(ValueError):
        flow.correct("inv-1", bad, request_id=shown)
    assert flow.decide("inv-1", approve=False, request_id=shown).status == "held"


def test_a_label_for_a_line_the_recovery_re_read_records_the_value_shown(tmp_path: Path) -> None:
    # The first reading found no lines, so a position means nothing in it.
    lines = balanced_read().line_items
    taxed = balanced_read(
        line_items=[lines[0], lines[1].model_copy(update={"tax_category": "standard"})],
        taxes=[VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=16.25)],
        total=266.25,
    )
    reader = FakeReader()
    whole = printed(taxed)
    regions = FakeRegions(ocr=whole, vision=taxed)
    flow = workflow(tmp_path, reader, regions=regions)
    read = taxed.model_copy(update={"line_items": []})
    flow.submit(reader.add(tmp_path / "inv-1.png", read, whole), RECEIVED)
    assert flow.item("inv-1")["recovery"]["resolved"]
    flow.correct("inv-1", {"line_items.0.qty": 3}, request_id=seen(flow, "inv-1"))
    assert flow.labels("inv-1") == [{"field": "line_items.0.qty", "read": 2, "corrected": 3}]


ACME = Vendor("Acme Cleaning", "monthly")


def test_a_vendor_added_in_the_app_is_known_when_the_invoice_is_checked_again(
    tmp_path: Path,
) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    read = balanced_read(vendor_name="Acme Cleaning")
    first = flow.submit(reader.add(tmp_path / "inv-1.png", read), RECEIVED)
    assert (first.verdict, first.failures) == ("flag", ["unknown_vendor"])

    flow.set_vendors([*flow.vendors(), ACME], version=flow.vendors_version())
    assert flow.status("inv-1").verdict == "flag"  # nothing changes until it is asked for

    again = flow.correct("inv-1", {}, request_id=seen(flow, "inv-1"))
    # A person already had it, so it still needs their approval and stays in their queue.
    assert (again.verdict, again.tool) == ("accept", "approve_for_payment")
    assert [s.invoice_id for s in flow.queue()] == ["inv-1"]
    assert flow.labels("inv-1") == []


def test_a_new_billing_cycle_is_used_by_the_recurring_checks(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.set_vendors([Vendor("Ninefold IT Support", "monthly")], version=flow.vendors_version())
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    second = balanced_read(invoice_number="NF01190", issue_date="2026-03-05")
    status = flow.submit(reader.add(tmp_path / "inv-2.png", second), RECEIVED)
    assert status.failures == ["recurring_two_in_period"]


def test_vendor_changes_are_saved_audited_and_listed(tmp_path: Path) -> None:
    flow = workflow(tmp_path, FakeReader())
    flow.set_vendors([Vendor("Ninefold IT Support", "quarterly"), ACME],
                     version=flow.vendors_version())  # fmt: skip
    flow.set_vendors([Vendor("Ninefold IT Support", "quarterly")], version=flow.vendors_version())
    assert [(c["vendor"], c["change"], c["reviewer"]) for c in flow.vendor_changes()] == [
        ("Acme Cleaning", "removed", REVIEWER),
        ("Ninefold IT Support", "billing changed from not recurring to quarterly", REVIEWER),
        ("Acme Cleaning", "added, billed monthly", REVIEWER),
    ]
    assert load_vendors(tmp_path / "workbench" / VENDORS) == tuple(flow.vendors())
    events = AuditLog(tmp_path / "workbench" / AUDIT_LOG).events()
    assert [e.event for e in events if e.tool == "update_vendors"].count("executed") == 2


def test_saving_an_unchanged_list_records_nothing(tmp_path: Path) -> None:
    flow = workflow(tmp_path, FakeReader())
    flow.set_vendors(flow.vendors(), version=flow.vendors_version())
    assert flow.vendor_changes() == []
    assert not (tmp_path / "workbench" / VENDORS).exists()


def test_a_list_changed_since_it_was_shown_is_not_overwritten(tmp_path: Path) -> None:
    flow = workflow(tmp_path, FakeReader())
    shown = flow.vendors_version()
    flow.set_vendors([*flow.vendors(), ACME], version=shown)
    with pytest.raises(StaleVendors):
        flow.set_vendors([], version=shown)
    assert ACME in flow.vendors()
