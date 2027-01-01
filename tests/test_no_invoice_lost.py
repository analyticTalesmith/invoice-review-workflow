"""No invoice is lost, and each takes effect once (ADR 0022).

The process is really killed here: a forked child stops dead at a chosen write, as a power cut
to the process would, and a new one opens the same working folder.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "langgraph.graph", reason="LangGraph runs in the container (ADR 0013)", exc_type=ImportError
)

from fastapi.testclient import TestClient  # noqa: E402

from invoice_processing.review_api import create_app  # noqa: E402
from invoice_processing.workflow import StaleRequest, Workflow, intake_folder  # noqa: E402
from test_verdict import balanced_read  # noqa: E402
from test_workflow import (  # noqa: E402
    REASON,
    RECEIVED,
    FakeReader,
    events,
    fail_to_save,
    seen,
    workflow,
)

KILLED = 9


def in_child(act: Callable[[], object]) -> int:
    """Run ``act`` in a forked process and return its exit code."""
    child = os.fork()
    if child == 0:
        code = 1
        try:
            act()
            code = 0
        finally:
            os._exit(code)
    return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])


def kill_before_write(number: int) -> None:
    """In a child: stop dead just before its ``number``-th lasting write."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    from invoice_processing.autonomy import AuditLog, SqliteInbox
    from invoice_processing.ledger import Ledger
    from invoice_processing.workflow import _Store  # pyright: ignore[reportPrivateUsage]

    writes = 0

    def counted(write: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            nonlocal writes
            writes += 1
            if writes == number:
                os._exit(KILLED)
            return write(*args, **kwargs)

        return wrapper

    for owner, names in (
        (_Store, ("add", "update", "add_label")),
        (AuditLog, ("append",)),
        (SqliteInbox, ("submit", "approve", "reject")),
        (Ledger, ("record", "revise", "mark_returned")),
        (SqliteSaver, ("put", "put_writes")),
    ):
        for name in names:
            setattr(owner, name, counted(getattr(owner, name)))


def lists_holding(flow: Workflow, invoice_id: str) -> list[str]:
    return [
        name for name, rows in flow.backlog().items() if invoice_id in {r.invoice_id for r in rows}
    ]


def client_of(flow: Workflow) -> TestClient:
    return TestClient(create_app(flow), base_url="http://localhost:8000")


# Gap 1: held invoices.


def test_a_held_invoice_is_listed_and_can_be_put_back_in_review(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    flow.decide("inv-1", approve=False, request_id=seen(flow, "inv-1"))
    assert lists_holding(flow, "inv-1") == ["held"]

    client = client_of(flow)
    [row] = client.get("/api/held").json()
    assert row["invoice_id"] == "inv-1" and "held it" in row["explanation"]
    assert client.post("/api/invoices/inv-1/reopen", json={}).status_code == 200
    # It gets the full review, even though it came from the clean list.
    assert lists_holding(flow, "inv-1") == ["review"]
    assert client.post("/api/invoices/inv-1/reopen", json={}).status_code == 409
    assert client.post("/api/invoices/inv-9/reopen", json={}).status_code == 404
    done = flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1"))
    assert done.status == "approved_for_payment"
    assert reader.calls == 1


def test_reopening_keeps_the_corrections_already_made(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    flow.correct("inv-1", {"invoice_number": "NF01115"}, request_id=seen(flow, "inv-1"))
    flow.decide("inv-1", approve=False, request_id=seen(flow, "inv-1"))
    assert flow.reopen("inv-1").invoice_number == "NF01115"


# Gap 2: files the intake does not read.


def test_every_file_the_intake_does_not_read_is_reported(tmp_path: Path) -> None:
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    inbox = tmp_path / "incoming"
    reader.add(inbox / "inv-1.PNG", balanced_read())  # the ending's case does not matter
    (inbox / "inv-1.json").write_text('{"received_date": "2026-03-04"}', encoding="utf-8")
    reader.add(inbox / "inv-2.png", balanced_read(invoice_number="NF02000"))
    (inbox / "inv-2.json").write_text("not json", encoding="utf-8")
    (inbox / "bill.pdf").write_bytes(b"%PDF")
    (inbox / "photo.jpg").write_bytes(b"jpg")
    (inbox / "more").mkdir()
    (inbox / "more" / "late.png").write_bytes(b"png")
    (inbox / ".gitkeep").touch()

    results = intake_folder(flow, inbox, today=RECEIVED)
    assert [(r.invoice_id, r.status) for r in results] == [
        ("inv-1", "awaiting_review"),
        ("inv-2", "failed"),
    ]
    files = {row["name"]: row["explanation"] for row in client_of(flow).get("/api/unread").json()}
    assert sorted(files) == ["bill.pdf", "inv-2.png", "more", "photo.jpg"]
    assert "PNG" in files["bill.pdf"]
    assert "JSONDecodeError" in files["inv-2.png"]

    # Dealt with, they leave the list at the next intake.
    (inbox / "inv-2.json").unlink()
    (inbox / "bill.pdf").unlink()
    intake_folder(flow, inbox, today=RECEIVED)
    assert sorted(f.name for f in flow.unread_files()) == ["more", "photo.jpg"]


def test_a_folder_whose_pages_were_all_received_is_not_reported(tmp_path: Path) -> None:
    # The planted pages sit in a folder of their own (runbook A.14).
    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    inbox = tmp_path / "incoming"
    flow.plant(reader.add(inbox / "week-9" / "inv-7.png", balanced_read()), RECEIVED)
    intake_folder(flow, inbox, today=RECEIVED)
    assert flow.unread_files() == []


def test_pages_an_intake_never_reached_stay_visible(tmp_path: Path) -> None:
    reader = FakeReader()
    inbox = tmp_path / "incoming"
    reader.add(inbox / "inv-1.png", balanced_read())
    reader.add(inbox / "inv-2.png", balanced_read(invoice_number="NF02000"))
    reader.read = lambda path: os._exit(KILLED)  # type: ignore[method-assign]
    intake = lambda: intake_folder(workflow(tmp_path, reader), inbox, today=RECEIVED)  # noqa: E731
    assert in_child(intake) == KILLED
    flow = workflow(tmp_path, FakeReader())
    assert lists_holding(flow, "inv-1") == ["stuck"]
    assert [f.name for f in flow.unread_files()] == ["inv-2.png"]  # inv-1 is an invoice now


# Gap 3: stopped runs carry on by themselves.


def test_a_run_killed_while_reading_carries_on_without_a_person(tmp_path: Path) -> None:
    dying, reader = FakeReader(), FakeReader()
    page = reader.add(tmp_path / "inv-1.png", balanced_read())
    dying.read = lambda path: os._exit(KILLED)  # type: ignore[method-assign]
    assert in_child(lambda: workflow(tmp_path, dying).submit(page, RECEIVED)) == KILLED
    flow = workflow(tmp_path, reader)
    assert client_of(flow).get("/api/attention").json()[0]["can_resume"]
    assert [r.status for r in flow.resume_stopped()] == ["awaiting_review"]
    assert lists_holding(flow, "inv-1") == ["clean"]


def test_the_next_intake_carries_on_runs_from_other_folders(tmp_path: Path) -> None:
    dying, reader = FakeReader(), FakeReader()
    page = reader.add(tmp_path / "old" / "inv-1.png", balanced_read())
    dying.read = lambda path: os._exit(KILLED)  # type: ignore[method-assign]
    assert in_child(lambda: workflow(tmp_path, dying).submit(page, RECEIVED)) == KILLED
    (tmp_path / "new").mkdir()
    results = intake_folder(workflow(tmp_path, reader), tmp_path / "new", today=RECEIVED)
    assert [(r.invoice_id, r.status) for r in results] == [("inv-1", "awaiting_review")]


def test_a_page_that_kills_every_run_is_left_for_a_person_after_three(tmp_path: Path) -> None:
    # Otherwise one bad page would take the server down at every start.
    dying, reader = FakeReader(), FakeReader()
    page = reader.add(tmp_path / "inv-1.png", balanced_read())
    dying.read = lambda path: os._exit(KILLED)  # type: ignore[method-assign]
    in_child(lambda: workflow(tmp_path, dying).submit(page, RECEIVED))
    start = lambda: workflow(tmp_path, dying).resume_stopped()  # noqa: E731
    assert [in_child(start) for _ in range(4)] == [KILLED, KILLED, KILLED, 0]
    flow = workflow(tmp_path, reader)
    assert flow.can_resume("inv-1")
    assert flow.resume("inv-1").status == "awaiting_review"


def test_a_run_another_process_is_working_on_is_left_alone(tmp_path: Path) -> None:
    import threading

    reading, go_on = threading.Event(), threading.Event()

    class SlowReader(FakeReader):
        def read(self, path: Path) -> Any:
            reading.set()
            assert go_on.wait(20)
            return super().read(path)

    slow = SlowReader()
    page = slow.add(tmp_path / "inv-1.png", balanced_read())
    intake = workflow(tmp_path, slow)
    worker = threading.Thread(target=lambda: intake.submit(page, RECEIVED))
    worker.start()
    assert reading.wait(20)
    server = workflow(tmp_path, FakeReader())
    try:
        assert server.resume_stopped() == []
        [row] = client_of(server).get("/api/attention").json()
        assert not row["can_resume"] and "being read" in row["explanation"].lower()
    finally:
        go_on.set()
        worker.join()
    assert lists_holding(server, "inv-1") == ["clean"]
    assert slow.calls == 1


def test_a_blocked_invoice_is_sent_again_once_the_policy_is_fixed(tmp_path: Path) -> None:
    reader = FakeReader()
    page = reader.add(tmp_path / "inv-1.png", balanced_read())
    still_wrong = workflow(tmp_path, reader, reviewers=[])
    still_wrong.submit(page, RECEIVED)
    assert still_wrong.reopen("inv-1").status == "blocked"
    fixed = workflow(tmp_path, reader)
    [row] = client_of(fixed).get("/api/attention").json()
    assert row["can_reopen"]
    assert fixed.reopen("inv-1").status == "awaiting_review"
    assert lists_holding(fixed, "inv-1") == ["clean"]  # never reviewed, so routed as new
    assert reader.calls == 1


def test_a_page_replaced_by_another_is_not_read_as_the_first(tmp_path: Path) -> None:
    dying, reader = FakeReader(), FakeReader()
    page = reader.add(tmp_path / "scan.png", balanced_read())
    dying.read = lambda path: os._exit(KILLED)  # type: ignore[method-assign]
    in_child(lambda: workflow(tmp_path, dying).submit(page, RECEIVED))
    reader.add(page, balanced_read(invoice_number="NF02000"))  # same name, another invoice
    flow = workflow(tmp_path, reader)
    assert [(r.status, r.reason) for r in flow.resume_stopped()] == [("failed", "PageChanged")]
    assert flow.submit(page, RECEIVED).invoice_number == "NF02000"
    assert lists_holding(flow, "scan") == ["stuck"]


def test_a_stopped_page_sent_again_under_another_name_is_read(tmp_path: Path) -> None:
    dying, reader = FakeReader(), FakeReader()
    page = reader.add(tmp_path / "scan.png", balanced_read())
    dying.read = lambda path: os._exit(KILLED)  # type: ignore[method-assign]
    in_child(lambda: workflow(tmp_path, dying).submit(page, RECEIVED))
    page.unlink()
    renamed = reader.add(tmp_path / "renamed.png", balanced_read())
    status = workflow(tmp_path, reader).submit(renamed, RECEIVED)
    assert (status.invoice_id, status.status) == ("scan", "awaiting_review")


# Gap 4 and the requirement itself: kill at every lasting write, restart, and finish.


def submit(flow: Workflow, tmp_path: Path) -> None:
    flow.submit(tmp_path / "inv-1.png", RECEIVED)


def approve(flow: Workflow, _: Path) -> None:
    flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1"))


def batch(flow: Workflow, _: Path) -> None:
    flow.approve_batch({"inv-1": seen(flow, "inv-1")})


def hold(flow: Workflow, _: Path) -> None:
    flow.decide("inv-1", approve=False, request_id=seen(flow, "inv-1"))


def correct(flow: Workflow, _: Path) -> None:
    corrections = {"invoice_number": "NF01115", "due_date": "2026-04-02"}
    flow.correct("inv-1", corrections, request_id=seen(flow, "inv-1"))


def give_back(flow: Workflow, _: Path) -> None:
    flow.return_to_vendor("inv-1", reason=REASON, request_id=seen(flow, "inv-1"))


def reopen(flow: Workflow, _: Path) -> None:
    flow.reopen("inv-1")


def decided_once_shown(flow: Workflow) -> str:
    """Approve as a reviewer does: what is shown, and again if it has changed since."""
    try:
        return flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1")).status
    except StaleRequest:
        return flow.decide("inv-1", approve=True, request_id=seen(flow, "inv-1")).status


@pytest.mark.parametrize("act", [submit, approve, batch, hold, correct, give_back, reopen])
def test_a_kill_at_any_write_loses_nothing_and_repeats_nothing(
    tmp_path: Path, act: Callable[[Workflow, Path], None]
) -> None:
    reader = FakeReader()
    start, work = tmp_path / "start", tmp_path / "work"
    page = reader.add(start / "inv-1.png", balanced_read())
    if act is not submit:
        flow = workflow(start, reader)
        flow.submit(page, RECEIVED)
        if act is reopen:
            hold(flow, start)
    reader.pages[str(work / "inv-1.png")] = reader.pages[str(page)]

    done = {"approve": "approved_for_payment", "batch": "approved_for_payment", "hold": "held",
            "give_back": "returned_to_vendor"}  # fmt: skip
    for write in range(1, 200):
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(start, work)

        def dies(number: int = write) -> None:
            flow = workflow(work, reader)
            kill_before_write(number)
            act(flow, work)

        code = in_child(dies)
        assert code in (0, KILLED)
        where = f"{act.__name__} killed before write {write}"

        flow = workflow(work, reader)
        flow.resume_stopped()
        if act is submit and not flow._store.exists("inv-1"):  # pyright: ignore[reportPrivateUsage]
            assert write == 1, where  # never recorded: the page is still in the folder
            flow.submit(work / "inv-1.png", RECEIVED)
        status = flow.status("inv-1").status
        finished = status in ("approved_for_payment", "returned_to_vendor")
        assert len(lists_holding(flow, "inv-1")) == (0 if finished else 1), where
        assert "stuck" not in lists_holding(flow, "inv-1"), where

        # What the reviewer asked for happened, or they are still asked; nothing in between.
        if act.__name__ in done:
            assert status in (done[act.__name__], "awaiting_review"), where
        if act is correct:
            labels = [label["field"] for label in flow.labels("inv-1")]
            number = flow.status("inv-1").invoice_number
            assert (labels, number) in (
                ([], "NF01114"),
                (["invoice_number", "due_date"], "NF01115"),
            ), where
        if status == "held":
            flow.reopen("inv-1")
        if status != "approved_for_payment" and status != "returned_to_vendor":
            assert decided_once_shown(flow) == "approved_for_payment", where
        executed = [
            e for e in _all_events(work) if e == ("executed", "auto_approve_clean")
            or e == ("executed", "approve_for_payment")
        ]  # fmt: skip
        assert len(executed) == (0 if status == "returned_to_vendor" else 1), where
        if code == 0:
            assert write > 3, where
            return
    pytest.fail("the action never finished")


def test_an_approval_right_after_an_intake_was_killed_is_never_dropped(tmp_path: Path) -> None:
    # The server was running all along, so nothing has carried the run on yet.
    reader = FakeReader()
    listed = 0
    for write in range(1, 200):
        folder = tmp_path / str(write)
        reader.add(folder / "inv-1.png", balanced_read())
        server = workflow(folder, reader)

        def dies(folder: Path = folder, number: int = write) -> None:
            intake = workflow(folder, reader)
            kill_before_write(number)
            submit(intake, folder)

        code = in_child(dies)
        if lists_holding(server, "inv-1") == ["clean"]:
            listed += 1
            assert decided_once_shown(server) == "approved_for_payment", write
        if code == 0:
            assert listed > 1  # some kills fell between listing it and waiting for the reviewer
            return
    pytest.fail("the intake never finished")


def _all_events(folder: Path) -> list[tuple[str, str | None]]:
    from invoice_processing.autonomy import AuditLog
    from invoice_processing.workflow import AUDIT_LOG

    log = AuditLog(folder / "workbench" / AUDIT_LOG)
    assert log.verify()
    return [(e.event, e.tool) for e in log.events()]


def test_a_return_the_gate_refuses_says_why_it_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from invoice_processing.autonomy import ActionBlocked, PolicyGate

    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)

    def refuse(*_: Any) -> None:
        raise ActionBlocked("policy_changed")

    monkeypatch.setattr(PolicyGate, "execute", refuse)
    give_back(flow, tmp_path)
    [row] = client_of(flow).get("/api/held").json()
    assert "return" in row["explanation"]


def test_a_decision_not_saved_is_finished_at_the_next_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from invoice_processing.workflow import RunStopped

    reader = FakeReader()
    flow = workflow(tmp_path, reader)
    flow.submit(reader.add(tmp_path / "inv-1.png", balanced_read()), RECEIVED)
    request_id = seen(flow, "inv-1")
    fail_to_save(flow, monkeypatch, "approved_for_payment")
    with pytest.raises(RunStopped):
        approve(flow, tmp_path)
    restarted = workflow(tmp_path, reader)
    assert [r.status for r in restarted.resume_stopped()] == ["approved_for_payment"]
    assert events(tmp_path, request_id).count("executed") == 1
