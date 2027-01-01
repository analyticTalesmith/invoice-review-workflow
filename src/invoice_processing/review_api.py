"""The review API (ADR 0012): the reviewer's queue, the clean list (ADR 0016), one item,
corrections and decisions.

Every response is the workflow's confirmed state after the call, so the screen never shows
a decision the workflow has not recorded. Decisions and corrections are quick (the page was
read on intake), so they answer synchronously.

Local only (ADR 0013): the host must be this machine, which defeats DNS rebinding; a
state-changing request whose ``Origin`` is not the review screen is refused; and bodies
must be JSON, which a cross-site form cannot send without a preflight this API never
grants.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, StrictInt, StrictStr
from starlette.middleware.trustedhost import TrustedHostMiddleware

from invoice_processing.vendors import VendorsError, parse_vendors
from invoice_processing.verdict import unconfirmed_inputs
from invoice_processing.workflow import (
    RETURN_NOT_RECORDED,
    CannotReopen,
    CannotResume,
    InvoiceStatus,
    NotAwaitingReview,
    NotInCleanList,
    RunStopped,
    StaleRequest,
    StaleVendors,
    Workflow,
)

LOCAL_HOSTS = ["localhost", "127.0.0.1"]
REVIEW_ORIGINS = frozenset(f"http://{host}:{port}" for host in LOCAL_HOSTS for port in (5173, 8000))
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Each check failure in the reviewer's words.
EXPLANATIONS = {
    "line_amount_mismatch": "A line's amount is not its quantity times its unit price.",
    "line_sum_mismatch": "The line amounts do not add up to the subtotal.",
    "tax_mismatch": "A tax amount is not its rate applied to the taxed lines.",
    "tax_category_unclear": (
        "The tax fits only if a line's exempt or reduced-rate mark was misread, or the vendor"
        " taxed the wrong line. Compare each line's mark with the page."
    ),
    "total_mismatch": "Subtotal, tax, shipping and discount do not add up to the total.",
    "due_before_issue": "The due date is before the issue date.",
    "issue_in_future": "The issue date is after the day the invoice arrived.",
    "impossible_date": "A date does not exist on the calendar.",
    "due_date_not_terms": (
        "The due date does not match the payment terms printed on the page. Check which one the"
        " vendor means before scheduling the payment."
    ),
    "duplicate_invoice_number": "This vendor already used this invoice number for another bill.",
    "malformed_tax_id": "The vendor's tax ID is not in the NN-NNNNNNN form.",
    "unknown_vendor": "The vendor is not on the approved vendor list.",
    "missing_invoice_number": "No invoice number is printed.",
    "missing_total": "No total is printed where it can be read.",
    "missing_vendor": "No vendor name is printed.",
    "duplicate_copy": "This is another copy of an invoice already received.",
    "returned_copy": "This is the invoice that was returned to the vendor, sent again unchanged.",
    "double_billing": (
        "The same line amounts were billed again under a new invoice number within 45 days."
    ),
    "recurring_two_in_period": "A second charge from this subscription in one billing period.",
    "recurring_amount_change": "The recurring amount changed from the last accepted invoice.",
    "recurring_extra_line": "A line was added to the usual recurring charge.",
}


# Why the policy gate refused to put an invoice before a reviewer, in words.
BLOCKED = {
    "not_enough_trusted_reviewers": "The policy file names no trusted reviewer.",
    "inbox_cannot_supply_distinct_identities": "The policy asks for more than one reviewer.",
    "no_inbox": "There is no review inbox to send it to.",
    "inbox_submit_failed": "It could not be saved to the review inbox.",
    "unknown_tool": "The policy file does not cover this kind of payment.",
}


# Why a file in the intake folder is not an invoice, in words.
UNREAD = {
    "waiting": "Waiting to be read. If no intake is running, run it again.",
    "not_a_page": "Not read: the intake reads PNG pages only. Convert it, then run the intake.",
    "subfolder": "A folder with files the intake has not read: it does not look inside folders.",
}


class Decision(BaseModel):
    approve: bool
    request_id: str  # the request the reviewer saw; a newer one is a conflict


class Return(BaseModel):
    reason: StrictStr  # why the invoice itself is wrong, for the vendor to correct
    request_id: str


class Seen(BaseModel):
    request_id: str


class Batch(BaseModel):
    shown: dict[str, str]  # each invoice in the clean list as shown, with its request


class Confirm(BaseModel):
    """Empty: a JSON body is required because a cross-site form cannot send one."""


class Vendors(BaseModel):
    vendors: list[dict[str, Any]]
    version: str  # the list the reviewer started from


class Corrections(BaseModel):
    corrections: dict[str, StrictStr | StrictInt | None]
    request_id: str


def create_app(workflow: Workflow, origins: frozenset[str] = REVIEW_ORIGINS) -> FastAPI:
    """``origins``: where the review screen is served; a state-changing request from any
    other page is refused."""
    app = FastAPI(title="Invoice review", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.workflow = workflow
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)

    @app.middleware("http")
    async def refuse_other_sites(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        unsafe = request.method not in _SAFE_METHODS
        if unsafe and origin is not None and origin not in origins:
            return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RunStopped)
    async def stopped_partway(  # pyright: ignore[reportUnusedFunction]
        _: Request, error: RunStopped
    ) -> JSONResponse:
        on_hold = workflow.status(error.invoice_id).status == "held"
        where = "On hold" if on_hold else "Needs attention"
        detail = f"{error.invoice_id} stopped partway; it is listed under {where}"
        return JSONResponse({"detail": detail}, status_code=500)

    def item_view(invoice_id: str) -> dict[str, Any]:
        try:
            item = workflow.item(invoice_id)
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        related: dict[str, str] = item["status"]["related"]
        item["failures"] = [
            {
                "detail": detail,
                "explanation": EXPLANATIONS.get(detail, detail),
                "related": _related(workflow, related[detail]) if detail in related else None,
            }
            for detail in item["status"]["failures"]
        ]
        item["suspected"] = [
            {
                "detail": detail,
                "explanation": EXPLANATIONS.get(detail, detail),
                "unconfirmed": unconfirmed_inputs(detail, item["decision"]["unconfirmed"]),
                "related": _related(workflow, earlier),
            }
            for detail, earlier in item["status"]["suspected"].items()
        ]
        # Absent on an invoice checked before ADR 0020.
        item["unused_amounts"] = item["decision"].get("unused_amounts", [])
        recovery: dict[str, Any] = item["recovery"] or {}
        before: dict[str, Any] | None = recovery.get("before")
        if before:
            failures: list[str] = before["failures"]
            before["explanations"] = [EXPLANATIONS.get(d, d) for d in failures]
        item["page_url"] = f"/api/invoices/{invoice_id}/page"
        del item["page_path"]
        return item

    @app.get("/api/queue")
    def queue() -> list[dict[str, Any]]:  # pyright: ignore[reportUnusedFunction]
        return [asdict(status) for status in workflow.queue()]

    @app.get("/api/clean")
    def clean() -> list[dict[str, Any]]:  # pyright: ignore[reportUnusedFunction]
        """The clean list. Only what identifies each invoice: a planted one must look like
        the rest until it is decided (ADR 0016)."""
        return [
            {
                "invoice_id": status.invoice_id,
                "request_id": status.request_id,
                "vendor_name": status.vendor_name,
                "invoice_number": status.invoice_number,
                "total_cents": status.total_cents,
            }
            for status in workflow.clean()
        ]

    @app.post("/api/clean/approve")
    def approve_clean(body: Batch) -> list[dict[str, Any]]:  # pyright: ignore[reportUnusedFunction]
        try:
            return [asdict(status) for status in workflow.approve_batch(body.shown)]
        except KeyError as error:
            raise HTTPException(404, str(error)) from None
        except (NotAwaitingReview, NotInCleanList, StaleRequest) as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/api/invoices/{invoice_id}/take-out")
    def take_out(  # pyright: ignore[reportUnusedFunction]
        invoice_id: str, body: Seen
    ) -> dict[str, Any]:
        try:
            workflow.take_out(invoice_id, request_id=body.request_id)
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        except (NotAwaitingReview, NotInCleanList, StaleRequest) as error:
            raise HTTPException(409, str(error)) from None
        return item_view(invoice_id)

    @app.get("/api/invoices/{invoice_id}")
    def item(invoice_id: str) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return item_view(invoice_id)

    @app.get("/api/invoices/{invoice_id}/page")
    def page(invoice_id: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            path = Path(workflow.item(invoice_id)["page_path"])
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        return FileResponse(path, media_type="image/png")

    @app.post("/api/invoices/{invoice_id}/corrections")
    def correct(  # pyright: ignore[reportUnusedFunction]
        invoice_id: str, body: Corrections
    ) -> dict[str, Any]:
        try:
            workflow.correct(invoice_id, body.corrections, request_id=body.request_id)
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        except (NotAwaitingReview, StaleRequest) as error:
            raise HTTPException(409, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return item_view(invoice_id)

    @app.post("/api/invoices/{invoice_id}/decision")
    def decide(  # pyright: ignore[reportUnusedFunction]
        invoice_id: str, body: Decision
    ) -> dict[str, Any]:
        try:
            return asdict(
                workflow.decide(invoice_id, approve=body.approve, request_id=body.request_id)
            )
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        except (NotAwaitingReview, StaleRequest) as error:
            raise HTTPException(409, str(error)) from None

    @app.post("/api/invoices/{invoice_id}/return")
    def return_to_vendor(  # pyright: ignore[reportUnusedFunction]
        invoice_id: str, body: Return
    ) -> dict[str, Any]:
        try:
            workflow.return_to_vendor(invoice_id, reason=body.reason, request_id=body.request_id)
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        except (NotAwaitingReview, StaleRequest) as error:
            raise HTTPException(409, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return item_view(invoice_id)

    @app.get("/api/returned")
    def returned() -> list[dict[str, Any]]:  # pyright: ignore[reportUnusedFunction]
        """The open disputes: invoices returned to their vendors, with why."""
        return [
            asdict(status)
            | {"return_reason": workflow.item(status.invoice_id)["returned"]["reason"]}
            for status in workflow.returned()
        ]

    @app.get("/api/attention")
    def attention() -> list[dict[str, Any]]:  # pyright: ignore[reportUnusedFunction]
        """Invoices in no other list: runs that stopped partway, and those the gate blocked.
        A planted one looks like the rest (ADR 0016)."""
        return [
            {
                "invoice_id": status.invoice_id,
                "status": status.status,
                "explanation": _attention(status, workflow.in_progress(status.invoice_id)),
                "can_resume": workflow.can_resume(status.invoice_id),
                "can_reopen": status.status == "blocked",
            }
            for status in workflow.stuck() + workflow.blocked()
        ]

    @app.post("/api/invoices/{invoice_id}/resume")
    def resume(invoice_id: str, _: Confirm) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        try:
            return asdict(workflow.resume(invoice_id))
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        except CannotResume as error:
            raise HTTPException(409, str(error)) from None

    @app.get("/api/held")
    def held() -> list[dict[str, Any]]:  # pyright: ignore[reportUnusedFunction]
        return [asdict(status) | {"explanation": _held(status)} for status in workflow.held()]

    @app.post("/api/invoices/{invoice_id}/reopen")
    def reopen(invoice_id: str, _: Confirm) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        """Check and route a held or blocked invoice again."""
        try:
            return asdict(workflow.reopen(invoice_id))
        except KeyError:
            raise HTTPException(404, f"no invoice {invoice_id}") from None
        except (CannotReopen, NotAwaitingReview) as error:
            raise HTTPException(409, str(error)) from None

    @app.get("/api/unread")
    def unread() -> list[dict[str, str]]:  # pyright: ignore[reportUnusedFunction]
        """Files in the intake folders that are not invoices."""
        return [
            asdict(file)
            | {"explanation": UNREAD.get(file.reason, f"It could not be read ({file.reason}).")}
            for file in workflow.unread_files()
        ]

    @app.get("/api/limits")
    def limits() -> dict[str, int]:  # pyright: ignore[reportUnusedFunction]
        # Read-only: set by whoever runs the service, in config/limits.json (ADR 0017).
        return {
            "clean_list_max_cents": workflow.settings.auto_approve_limit_cents,
            "large_payment_from_cents": workflow.settings.large_payment_cents,
        }

    def vendors_view() -> dict[str, Any]:
        return {
            "vendors": [asdict(vendor) for vendor in workflow.vendors()],
            "version": workflow.vendors_version(),
            "changes": workflow.vendor_changes(),
        }

    @app.get("/api/vendors")
    def vendors() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return vendors_view()

    @app.post("/api/vendors")
    def save_vendors(body: Vendors) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        """The reviewer may change these, unlike the money limits (ADR 0021)."""
        try:
            workflow.set_vendors(parse_vendors({"vendors": body.vendors}), version=body.version)
        except VendorsError as error:
            raise HTTPException(422, str(error)) from None
        except StaleVendors as error:
            raise HTTPException(409, str(error)) from None
        return vendors_view()

    @app.get("/api/metrics")
    def metrics() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return asdict(workflow.gate_metrics())

    return app


def _held(status: InvoiceStatus) -> str:
    """Why an invoice is on hold, in the reviewer's words."""
    if status.reason is None:
        return "You held it instead of approving it."
    if status.reason == RETURN_NOT_RECORDED:
        return "You returned it to the vendor, but the approval policy refused to record that."
    return f"Putting it back in review failed ({status.reason}). Fix the cause, then try again."


def _attention(status: InvoiceStatus, in_progress: bool) -> str:
    """Why an invoice needs attention, in the reviewer's words."""
    if status.status == "blocked":
        reason = status.reason or ""
        return f"Blocked by the approval policy. {BLOCKED.get(reason, reason)}"
    if in_progress:
        return "Being read or saved right now."
    error = f" ({status.reason})" if status.reason else ""
    if status.status == "awaiting_review":
        return f"Your decision was recorded, but its result could not be saved{error}."
    if status.reason:
        return f"Reading or checking this page failed{error}. Fix the cause, then try again."
    return "Reading this page was cut short. Try again, or run the intake again."


def _related(workflow: Workflow, invoice_id: str) -> dict[str, Any]:
    """The earlier invoice a history check matched, for the side-by-side view."""
    earlier = workflow.item(invoice_id)
    return {
        "invoice_id": invoice_id,
        "status": earlier["status"]["status"],
        "fields": earlier["fields"],
        "page_url": f"/api/invoices/{invoice_id}/page",
    }
