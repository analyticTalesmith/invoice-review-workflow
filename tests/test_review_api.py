"""The review API (ADR 0012): the reviewer's queue, one item, corrections and decisions.

Local only: requests must name this machine as their host, and a state-changing request
from another site's page is refused. Runs in the container with the workflow (ADR 0013).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, cast

import pytest

pytest.importorskip(
    "langgraph.graph", reason="LangGraph runs in the container (ADR 0013)", exc_type=ImportError
)

from fastapi.testclient import TestClient  # noqa: E402

from invoice_processing.checks import REASON_BY_DETAIL  # noqa: E402
from invoice_processing.review_api import EXPLANATIONS, REVIEW_ORIGINS, create_app  # noqa: E402
from invoice_processing.workflow import Workflow  # noqa: E402
from test_verdict import balanced_read  # noqa: E402
from test_workflow import (  # noqa: E402
    FakeReader,
    OneBadPage,
    deposit_page,
    fail_to_save,
    unconfirmed_rebill,
    workflow,
)

RECEIVED = date(2026, 3, 9)
UI = "http://localhost:5173"


def seen(client: TestClient, invoice_id: str = "inv-1") -> str:
    """The request the reviewer is looking at."""
    return client.get(f"/api/invoices/{invoice_id}").json()["status"]["request_id"]


@pytest.fixture
def setup(tmp_path: Path) -> tuple[TestClient, FakeReader, Path]:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    return client, reader, tmp_path


def test_the_clean_list_shows_only_what_identifies_each_invoice(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    # No verdict or failures: a planted invoice must look like any other (ADR 0016).
    client, _, _ = setup
    assert client.get("/api/queue").json() == []
    response = client.get("/api/clean")
    assert response.status_code == 200
    [row] = response.json()
    assert row == {
        "invoice_id": "inv-1",
        "request_id": seen(client),
        "vendor_name": "Ninefold IT Support",
        "invoice_number": "NF01114",
        "total_cents": 26_300,
    }


def test_the_clean_list_is_approved_as_shown(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    shown = {"inv-1": seen(client)}
    response = client.post("/api/clean/approve", json={"shown": shown})
    assert response.status_code == 200
    assert [row["status"] for row in response.json()] == ["approved_for_payment"]
    again = client.post("/api/clean/approve", json={"shown": shown})
    assert again.status_code == 409


def test_an_invoice_taken_out_of_the_clean_list_joins_the_queue(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    response = client.post("/api/invoices/inv-1/take-out", json={"request_id": seen(client)})
    assert response.status_code == 200
    assert [row["invoice_id"] for row in client.get("/api/queue").json()] == ["inv-1"]
    assert client.get("/api/clean").json() == []
    again = client.post("/api/invoices/inv-1/take-out", json={"request_id": seen(client)})
    assert again.status_code == 409


def test_an_item_shows_fields_with_their_boxes(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    item = client.get("/api/invoices/inv-1").json()
    assert item["fields"]["total_cents"]["bbox"] == [40, 220, 600, 240]
    assert item["status"]["status"] == "awaiting_review"
    assert item["page_url"] == "/api/invoices/inv-1/page"


def test_a_flag_is_explained_in_words_beside_the_earlier_invoice(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, reader, tmp_path = setup
    client.post("/api/invoices/inv-1/decision", json={"approve": True, "request_id": seen(client)})
    flow = cast(Workflow, client.app.state.workflow)  # type: ignore[attr-defined]
    rebill = balanced_read(invoice_number="NF01190", issue_date="2026-03-05")
    flow.submit(reader.add(tmp_path / "inv-2.png", rebill), RECEIVED)

    item = client.get("/api/invoices/inv-2").json()
    [failure] = item["failures"]
    assert failure["detail"] == "double_billing"
    assert "same line amounts" in failure["explanation"]
    assert failure["related"]["invoice_id"] == "inv-1"
    assert failure["related"]["fields"]["invoice_number"]["value"] == "NF01114"
    assert failure["related"]["page_url"] == "/api/invoices/inv-1/page"


def test_the_page_image_is_served(setup: tuple[TestClient, FakeReader, Path]) -> None:
    client, _, tmp_path = setup
    response = client.get("/api/invoices/inv-1/page")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == (tmp_path / "inv-1.png").read_bytes()


def test_approving_returns_the_confirmed_state(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    response = client.post(
        "/api/invoices/inv-1/decision", json={"approve": True, "request_id": seen(client)}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved_for_payment"
    assert client.get("/api/clean").json() == []


def test_a_correction_returns_the_rechecked_item(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    response = client.post(
        "/api/invoices/inv-1/corrections",
        json={"corrections": {"invoice_number": "NF01115"}, "request_id": seen(client)},
    )
    assert response.status_code == 200
    item = response.json()
    assert item["fields"]["invoice_number"]["status"] == "corrected"
    assert item["labels"] == [
        {"field": "invoice_number", "read": "NF01114", "corrected": "NF01115"}
    ]


def test_deciding_twice_is_a_conflict(setup: tuple[TestClient, FakeReader, Path]) -> None:
    client, _, _ = setup
    client.post("/api/invoices/inv-1/decision", json={"approve": False, "request_id": seen(client)})
    response = client.post(
        "/api/invoices/inv-1/decision", json={"approve": True, "request_id": seen(client)}
    )
    assert response.status_code == 409


def test_an_unknown_field_correction_is_refused(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    response = client.post(
        "/api/invoices/inv-1/corrections",
        json={"corrections": {"line_items": []}, "request_id": seen(client)},
    )
    assert response.status_code == 422


def test_an_unknown_invoice_is_not_found(setup: tuple[TestClient, FakeReader, Path]) -> None:
    client, _, _ = setup
    assert client.get("/api/invoices/nope").status_code == 404
    assert client.get("/api/invoices/nope/page").status_code == 404


def test_metrics_report_the_gate(setup: tuple[TestClient, FakeReader, Path]) -> None:
    client, _, _ = setup
    client.post("/api/invoices/inv-1/decision", json={"approve": True, "request_id": seen(client)})
    metrics = client.get("/api/metrics").json()
    assert metrics["decided"] == 1
    assert metrics["approval_rate"] == 1.0


def test_a_request_for_another_host_is_refused(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    # A page on another site that rebinds its DNS name to this machine still sends its
    # own name as the host.
    client, _, _ = setup
    response = client.get("/api/queue", headers={"host": "attacker.example"})
    assert response.status_code == 400


def test_a_decision_from_another_sites_page_is_refused(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    response = client.post(
        "/api/invoices/inv-1/decision",
        json={"approve": True, "request_id": seen(client)},
        headers={"origin": "https://attacker.example"},
    )
    assert response.status_code == 403
    assert client.get("/api/clean").json() != []


def test_the_review_screen_may_decide(setup: tuple[TestClient, FakeReader, Path]) -> None:
    client, _, _ = setup
    response = client.post(
        "/api/invoices/inv-1/decision",
        json={"approve": True, "request_id": seen(client)},
        headers={"origin": UI},
    )
    assert response.status_code == 200


def test_a_decision_sent_as_a_plain_form_is_refused(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    # A cross-site form can send text/plain without a preflight; only JSON is accepted.
    client, _, _ = setup
    response = client.post(
        "/api/invoices/inv-1/decision",
        content='{"approve": true}',
        headers={"content-type": "text/plain"},
    )
    assert response.status_code == 422
    assert client.get("/api/clean").json() != []


def test_a_stale_decision_is_a_conflict(setup: tuple[TestClient, FakeReader, Path]) -> None:
    client, _, _ = setup
    old = seen(client)
    client.post(
        "/api/invoices/inv-1/corrections",
        json={"corrections": {"invoice_number": "NF01115"}, "request_id": old},
    )
    response = client.post(
        "/api/invoices/inv-1/decision", json={"approve": True, "request_id": old}
    )
    assert response.status_code == 409


def test_a_mistyped_correction_is_unprocessable(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    response = client.post(
        "/api/invoices/inv-1/corrections",
        json={"corrections": {"total_cents": "263.00"}, "request_id": seen(client)},
    )
    assert response.status_code == 422
    assert client.get("/api/invoices/inv-1").status_code == 200


def test_the_server_refuses_a_reviewer_missing_from_the_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from invoice_processing.review_server import build_workflow

    monkeypatch.setenv("INVOICE_REVIEWER", "not-on-the-list")
    with pytest.raises(ValueError, match="not a reviewer"):
        build_workflow()


def test_a_recovered_flag_says_in_words_what_it_was_flagged_for(tmp_path: Path) -> None:
    from invoice_processing.vision import VisionTax
    from test_recovery import FakeRegions, printed

    page = balanced_read()
    misread = page.model_copy(
        update={"taxes": [VisionTax(label="Sales tax (6.5%)", rate_percent=6.5, amount=16.25)]}
    )
    reader = FakeReader()
    flow = workflow(tmp_path, reader, regions=FakeRegions(vision=page))
    flow.submit(reader.add(tmp_path / "inv-1.png", misread, printed(page)), RECEIVED)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    recovery = client.get("/api/invoices/inv-1").json()["recovery"]
    assert recovery["resolved"]
    assert recovery["before"]["failures"] == ["tax_mismatch", "total_mismatch"]
    words = recovery["before"]["explanations"]
    assert len(words) == 2 and not {"tax_mismatch", "total_mismatch"} & set(words)


def test_an_invoice_is_returned_to_the_vendor_with_a_reason(tmp_path: Path) -> None:
    from test_workflow import WRONG_TAX

    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read(**WRONG_TAX)), RECEIVED)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    request_id = seen(client)
    empty = client.post("/api/invoices/inv-1/return", json={"reason": "", "request_id": request_id})
    assert empty.status_code == 422
    response = client.post(
        "/api/invoices/inv-1/return", json={"reason": "Tax overstated", "request_id": request_id}
    )
    assert response.status_code == 200
    assert response.json()["status"]["status"] == "returned_to_vendor"
    assert response.json()["returned"]["reason"] == "Tax overstated"
    [row] = client.get("/api/returned").json()
    assert (row["invoice_id"], row["return_reason"]) == ("inv-1", "Tax overstated")
    again = client.post(
        "/api/invoices/inv-1/return", json={"reason": "Tax overstated", "request_id": request_id}
    )
    assert again.status_code == 409  # already decided


def test_the_screens_origin_can_be_configured_and_others_stay_refused(tmp_path: Path) -> None:
    # On k3d the screen is served on another port (deploy/helm); only that origin is added.
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    client = TestClient(
        create_app(flow, origins=frozenset({"http://localhost:8080"})),
        base_url="http://localhost:8000",
    )
    body = {"approve": False, "request_id": seen(client)}
    refused = client.post("/api/invoices/inv-1/decision", json=body,
                          headers={"origin": "http://localhost:5173"})  # fmt: skip
    assert refused.status_code == 403
    allowed = client.post("/api/invoices/inv-1/decision", json=body,
                          headers={"origin": "http://localhost:8080"})  # fmt: skip
    assert allowed.status_code == 200


def test_the_server_reads_extra_origins_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from invoice_processing.review_server import review_origins

    assert review_origins() == REVIEW_ORIGINS
    monkeypatch.setenv("REVIEW_ORIGINS", "http://localhost:8080, http://127.0.0.1:8080")
    assert review_origins() == frozenset({"http://localhost:8080", "http://127.0.0.1:8080"})


def test_the_screen_can_show_the_limits_in_force(tmp_path: Path) -> None:
    from invoice_processing.workflow import WorkflowSettings

    flow = workflow(
        tmp_path,
        FakeReader(),
        settings=WorkflowSettings(
            frozenset({"Ninefold IT Support"}),
            auto_approve_limit_cents=25_000,
            large_payment_cents=500_000,
        ),
    )
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    assert client.get("/api/limits").json() == {
        "clean_list_max_cents": 25_000,
        "large_payment_from_cents": 500_000,
    }
    # Read-only: the reviewer cannot widen their own one-click list (ADR 0017).
    assert client.post("/api/limits", headers={"Origin": UI}).status_code == 405


def test_every_failure_is_explained_to_the_reviewer() -> None:
    assert set(REASON_BY_DETAIL) == set(EXPLANATIONS)


def test_a_possible_double_bill_is_explained_beside_the_earlier_invoice(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    unconfirmed_rebill(flow, reader, tmp_path)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    item = client.get("/api/invoices/inv-2").json()
    assert item["failures"] == []
    [suspicion] = item["suspected"]
    assert "same line amounts" in suspicion["explanation"]
    assert suspicion["unconfirmed"] == ["issue_date"]
    assert suspicion["related"]["invoice_id"] == "inv-1"


def test_what_needs_attention_lists_stopped_and_blocked_invoices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from invoice_processing.workflow import intake_folder

    reader = OneBadPage()
    flow = workflow(tmp_path, reader)
    inbox = tmp_path / "incoming"
    reader.add(inbox / "inv-1.png", balanced_read())
    reader.add(inbox / "inv-2.png", balanced_read(invoice_number="NF02000"))
    intake_folder(flow, inbox, today=RECEIVED)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    fail_to_save(flow, monkeypatch, "approved_for_payment")
    failed = client.post(
        "/api/invoices/inv-2/decision", json={"approve": True, "request_id": seen(client, "inv-2")}
    )
    assert failed.status_code == 500
    assert "Needs attention" in failed.json()["detail"]

    rows = {row["invoice_id"]: row for row in client.get("/api/attention").json()}
    assert rows["inv-1"]["can_resume"] and "ConnectionError" in rows["inv-1"]["explanation"]
    assert rows["inv-2"]["can_resume"] and "decision" in rows["inv-2"]["explanation"]

    finished = client.post("/api/invoices/inv-2/resume", json={})
    assert finished.json()["status"] == "approved_for_payment"
    assert client.post("/api/invoices/inv-2/resume", json={}).status_code == 409
    assert client.post("/api/invoices/inv-9/resume", json={}).status_code == 404
    assert client.post("/api/invoices/inv-1/resume", json={}).status_code == 500  # still broken


def test_a_blocked_invoice_needs_attention_with_its_reason_in_words(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader, reviewers=[])
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    [row] = client.get("/api/attention").json()
    assert (row["invoice_id"], row["can_resume"]) == ("inv-1", False)
    assert "reviewer" in row["explanation"]


def test_an_unused_amount_is_shown_to_the_reviewer_with_its_label(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(deposit_page(reader, tmp_path), RECEIVED)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    item = client.get("/api/invoices/inv-1").json()
    assert item["unused_amounts"] == [
        {"cents": -7890, "text": "Deposit received -$78.90", "bbox": [40, 500, 600, 520]}
    ]


def test_an_invoice_decided_before_unused_amounts_existed_still_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(deposit_page(reader, tmp_path), RECEIVED)
    item = flow.item("inv-1")
    del item["decision"]["unused_amounts"]

    def old_item(invoice_id: str) -> dict[str, Any]:
        return item

    monkeypatch.setattr(flow, "item", old_item)
    client = TestClient(create_app(flow), base_url="http://localhost:8000")
    assert client.get("/api/invoices/inv-1").json()["unused_amounts"] == []


def test_the_vendor_settings_are_shown_and_saved(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    shown = client.get("/api/vendors").json()
    assert shown["vendors"] == [{"name": "Ninefold IT Support", "billing": None}]
    assert shown["changes"] == []
    body = {
        "version": shown["version"],
        "vendors": [*shown["vendors"], {"name": "Acme Cleaning", "billing": "monthly"}],
    }
    saved = client.post("/api/vendors", json=body)
    assert saved.status_code == 200
    # In name order, so the list is easy to scan.
    assert [v["name"] for v in saved.json()["vendors"]] == ["Acme Cleaning", "Ninefold IT Support"]
    assert saved.json()["changes"][0]["change"] == "added, billed monthly"
    assert client.post("/api/vendors", json=body).status_code == 409  # changed since shown


def test_a_bad_vendor_list_is_refused_with_the_reason(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    version = client.get("/api/vendors").json()["version"]
    for vendor in ({"name": "", "billing": None}, {"name": "Acme", "billing": "weekly"}):
        refused = client.post("/api/vendors", json={"version": version, "vendors": [vendor]})
        assert refused.status_code == 422
        assert isinstance(refused.json()["detail"], str)  # words the screen can show


def test_another_sites_page_cannot_change_the_vendors(
    setup: tuple[TestClient, FakeReader, Path],
) -> None:
    client, _, _ = setup
    version = client.get("/api/vendors").json()["version"]
    refused = client.post(
        "/api/vendors",
        json={"version": version, "vendors": []},
        headers={"origin": "https://example.com"},
    )
    assert refused.status_code == 403


def test_the_server_starts_from_the_saved_vendor_list_else_the_starting_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from invoice_processing.review_server import workflow_settings
    from invoice_processing.vendors import Vendor, save_vendors

    monkeypatch.setenv("WORKBENCH_DIR", str(tmp_path))
    assert "Ninefold IT Support" in workflow_settings().known_vendors
    save_vendors(tmp_path / "vendors.json", [Vendor("Acme  Cleaning", "monthly")])
    settings = workflow_settings()
    assert settings.known_vendors == {"Acme Cleaning"}
    assert settings.cadences == {"acme cleaning": "monthly"}
