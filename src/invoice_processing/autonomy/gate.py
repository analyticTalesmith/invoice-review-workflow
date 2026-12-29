"""The policy gate: enforces configured tiers at the tool boundary."""

import hashlib
import hmac
import statistics
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar

from .audit import AuditEvent, AuditLog
from .canonical import canonical_json
from .config import PolicyConfig, PolicyConfigError, Tier, ToolPolicy
from .inbox import ActorIdentity, ApprovalInbox, ReviewDecision, ReviewItem

T = TypeVar("T")
Status = Literal["allowed", "pending", "blocked", "approved", "rejected", "executed"]
_FINAL = ("approved", "rejected")


class ActionBlocked(Exception):
    """The gate refused to run, or to record, an action."""


@dataclass(frozen=True)
class GateResult:
    request_id: str
    status: Status
    reason: str | None = None


@dataclass(frozen=True)
class GateMetrics:
    """Measures of the human gate. Seeded known-bad items are counted only in the seeded fields."""

    decided: int
    approval_rate: float | None
    override_rate: float | None
    median_seconds_to_decide: float | None
    seeded_decided: int
    seeded_catch_rate: float | None


class PolicyGate:
    """Decides whether a tool call may run.

    Project code calls ``request`` with the tool name and arguments, then ``execute`` with the same
    arguments and the callable that performs the action. Tiers, reviewers and thresholds come only
    from the trusted ``PolicyConfig``; nothing in the arguments or summary can change them.
    ``seeded`` and ``recommendation`` are set by trusted project code, never by model output.
    """

    def __init__(
        self,
        config: PolicyConfig,
        audit: AuditLog,
        inbox: ApprovalInbox | None,
        *,
        digest_key: bytes,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if len(digest_key) < 32:
            raise ValueError("digest_key must be at least 32 bytes")
        self._digest_key = digest_key
        self._config = config
        self._audit = audit
        self._inbox = inbox
        self._now = now

    def action_digest(self, tool: str, arguments: Mapping[str, Any]) -> str:
        """Binds a decision to one exact action without storing its content.

        Keyed (HMAC-SHA256), so a leaked audit log cannot be brute-forced back to low-entropy
        arguments without the key. Raises TypeError if the arguments are not plain JSON values.
        """
        canonical = canonical_json({"tool": tool, "arguments": dict(arguments)})
        return hmac.new(self._digest_key, canonical.encode(), hashlib.sha256).hexdigest()

    def request(
        self,
        tool: str,
        arguments: Mapping[str, Any],
        *,
        summary: str = "",
        recommendation: Literal["approve", "reject"] | None = None,
        seeded: bool = False,
    ) -> GateResult:
        request_id = uuid.uuid4().hex
        policy = self._config.tools.get(tool)
        detail = {"recommendation": recommendation, "seeded": seeded,
                  "required_approvals": policy.required_approvals if policy else None}
        try:
            digest = self.action_digest(tool, arguments)
        except TypeError:
            self._record("requested", request_id, tool=tool, detail=detail)
            return self._block(request_id, tool, None, "arguments_not_plain_json")
        if policy is None:
            self._record("requested", request_id, tool=tool, action_digest=digest, detail=detail)
            return self._block(request_id, tool, None, "unknown_tool")
        self._record(
            "requested", request_id, tool=tool, tier=policy.tier, action_digest=digest,
            detail=detail,
        )
        if policy.tier <= Tier.UNDOABLE:
            return self._allow(request_id, policy, "tier")
        if not seeded and self._graduated(policy):
            return self._allow(request_id, policy, "graduated")
        reason = self._unreviewable(policy)
        if reason or self._inbox is None:
            return self._block(request_id, tool, policy.tier, reason or "no_inbox")
        try:
            item = ReviewItem(
                request_id, tool, policy.tier, digest, policy.required_approvals, summary
            )
            self._inbox.submit(item)
        except Exception:
            return self._block(request_id, tool, policy.tier, "inbox_submit_failed")
        self._record("pending", request_id, tool=tool, tier=policy.tier)
        return GateResult(request_id, "pending")

    def status(self, request_id: str) -> GateResult:
        """Current state, after collecting any new decisions from the inbox."""
        events = self._request_events(request_id)
        state = _state(events)
        if state != "pending":
            return GateResult(request_id, state)
        requested = events[0]
        self._collect_decisions(requested)
        decisions = [e for e in self._request_events(request_id) if e.event == "decision_recorded"]
        if any(e.detail["verdict"] == "reject" for e in decisions):
            return self._finalize(requested, "rejected", decisions)
        approvers = {
            e.actor_id for e in decisions
            if e.detail["verdict"] == "approve" and e.actor_id in self._config.reviewers
        }
        if len(approvers) >= requested.detail["required_approvals"]:
            return self._finalize(requested, "approved", decisions)
        return GateResult(request_id, "pending")

    def execute(
        self, request_id: str, arguments: Mapping[str, Any], action: Callable[[], T]
    ) -> T:
        """Run ``action`` once, only if policy allows this exact request right now."""
        result = self.status(request_id)
        requested = self._request_events(request_id)[0]
        tool = requested.tool or ""
        policy = self._config.tools.get(tool)
        refusal = None
        if result.status not in ("allowed", "approved"):
            refusal = f"status_{result.status}"
        elif requested.action_digest != self._digest_or_none(tool, arguments):
            refusal = "arguments_differ_from_request"
        elif requested.detail.get("seeded"):
            refusal = "seeded_item"
        elif policy is None or policy.tier != requested.tier:
            refusal = "policy_changed"
        elif result.status == "approved" and not self._approvers_still_trusted(request_id, policy):
            refusal = "approvers_no_longer_trusted"
        elif self._allowed_basis(request_id) == "graduated" and not self._graduated(policy):
            refusal = "autonomy_no_longer_granted"
        if refusal is None and not self._record(
            "executed", request_id, tool=tool, tier=requested.tier,
            action_digest=requested.action_digest,
        ):
            refusal = "already_executed"
        if refusal is not None:
            self._record("execution_refused", request_id, tool=tool, detail={"reason": refusal})
            raise ActionBlocked(refusal)
        try:
            return action()
        except Exception as error:
            self._record(
                "execution_failed", request_id, tool=tool, detail={"error": type(error).__name__}
            )
            raise

    def grant_autonomy(self, tool: str, actor: ActorIdentity) -> None:
        """Record the user's consent to run a Tier 2 tool without review once evidence allows."""
        policy = self._config.tools.get(tool)
        if policy is None or policy.tier != Tier.OPT_IN or policy.graduation is None:
            raise PolicyConfigError(f"{tool!r} is not a Tier 2 tool with a graduation threshold")
        if not self._trusted(actor):
            self._record("consent_refused", None, tool=tool)
            raise ActionBlocked("consent requires a trusted reviewer")
        self._record("autonomy_granted", None, tool=tool, actor_id=actor.actor_id)

    def revoke_autonomy(self, tool: str, actor: ActorIdentity) -> None:
        """Withdraw consent. Anyone may make policy stricter; it applies immediately.

        The actor is recorded only if trusted, so the log never names an unverified identity.
        """
        trusted = self._trusted(actor)
        self._record(
            "autonomy_revoked", None, tool=tool, actor_id=actor.actor_id if trusted else None,
            detail={} if trusted else {"actor": "unverified"},
        )

    def metrics(self, tool: str | None = None) -> GateMetrics:
        events = self._audit.events()
        requests = {
            e.request_id: e for e in events
            if e.event == "requested" and (tool is None or e.tool == tool)
        }
        finals = [e for e in events if e.event in _FINAL and e.request_id in requests]
        human = [e for e in finals if not requests[e.request_id].detail.get("seeded")]
        seeded = [e for e in finals if requests[e.request_id].detail.get("seeded")]
        recommended = [e for e in human if requests[e.request_id].detail.get("recommendation")]
        overrides = [
            e for e in recommended
            if _verdict(e.event) != requests[e.request_id].detail.get("recommendation")
        ]
        durations = [
            (datetime.fromisoformat(e.detail["decided_at"]) - requests[e.request_id].at)
            .total_seconds()
            for e in human
        ]
        return GateMetrics(
            decided=len(human),
            approval_rate=_rate(sum(e.event == "approved" for e in human), len(human)),
            override_rate=_rate(len(overrides), len(recommended)),
            median_seconds_to_decide=statistics.median(durations) if durations else None,
            seeded_decided=len(seeded),
            seeded_catch_rate=_rate(sum(e.event == "rejected" for e in seeded), len(seeded)),
        )

    def _unreviewable(self, policy: ToolPolicy) -> str | None:
        if len(self._config.reviewers) < policy.required_approvals:
            return "not_enough_trusted_reviewers"
        if policy.required_approvals > 1 and (
            self._inbox is None or not self._inbox.supports_distinct_identities
        ):
            return "inbox_cannot_supply_distinct_identities"
        return None

    def _graduated(self, policy: ToolPolicy) -> bool:
        if policy.tier != Tier.OPT_IN or policy.graduation is None:
            return False
        events = self._audit.events()
        consent = [
            e for e in events
            if e.tool == policy.name and e.event in ("autonomy_granted", "autonomy_revoked")
        ]
        if not consent or consent[-1].event != "autonomy_granted":
            return False
        if consent[-1].actor_id not in self._config.reviewers:
            return False
        requested = {
            e.request_id: bool(e.detail.get("seeded")) for e in events
            if e.event == "requested" and e.tool == policy.name
        }
        finals = [e for e in events if e.event in _FINAL and e.request_id in requested]
        real = [e.event for e in finals if not requested[e.request_id]]
        seeded = [e.event for e in finals if requested[e.request_id]]
        rules = policy.graduation
        return (
            len(real) >= rules.min_reviewed
            and real.count("approved") / len(real) >= rules.min_approval_precision
            and len(seeded) >= rules.min_seeded
            and seeded.count("rejected") / len(seeded) >= rules.min_seeded_catch_rate
        )

    def _collect_decisions(self, requested: AuditEvent) -> None:
        if self._inbox is None or requested.request_id is None:
            return
        seen = {
            (e.event, e.actor_id, e.detail.get("verdict"), e.detail.get("why"))
            for e in self._request_events(requested.request_id)
        }
        try:
            decisions = list(self._inbox.decisions(requested.request_id))
        except Exception:
            return  # an unreadable inbox leaves the request pending
        for decision in decisions:
            why = self._untrusted_reason(decision, requested)
            event = "decision_ignored" if why else "decision_recorded"
            actor_id = None if why else decision.actor.actor_id
            verdict = str(decision.verdict)
            key = (event, actor_id, verdict, why)
            if key in seen:
                continue
            seen.add(key)
            decided_at = (decision.decided_at or self._now()).isoformat()
            self._record(
                event, requested.request_id, tool=requested.tool, actor_id=actor_id,
                detail={"verdict": verdict, "decided_at": decided_at}
                | ({"why": why} if why else {}),
            )

    def _untrusted_reason(self, decision: ReviewDecision, requested: AuditEvent) -> str | None:
        if decision.request_id != requested.request_id:
            return "wrong_request"
        if decision.action_digest != requested.action_digest:
            return "action_digest_mismatch"
        if decision.verdict not in ("approve", "reject"):
            return "unknown_verdict"
        if not self._trusted(decision.actor):
            return "untrusted_actor"
        return None

    def _trusted(self, actor: ActorIdentity) -> bool:
        return (
            actor.authenticated is True
            and bool(actor.actor_id)
            and actor.actor_id in self._config.reviewers
        )

    def _finalize(
        self, requested: AuditEvent, status: Literal["approved", "rejected"],
        decisions: list[AuditEvent],
    ) -> GateResult:
        decisive = [e for e in decisions if e.detail["verdict"] == _verdict(status)]
        self._record(
            status, requested.request_id, tool=requested.tool, tier=requested.tier,
            action_digest=requested.action_digest,
            detail={"decided_at": decisive[-1].detail["decided_at"],
                    "approvers": sorted({e.actor_id or "" for e in decisive})},
        )
        return GateResult(requested.request_id or "", status)

    def _digest_or_none(self, tool: str, arguments: Mapping[str, Any]) -> str | None:
        try:
            return self.action_digest(tool, arguments)
        except TypeError:
            return None

    def _approvers_still_trusted(self, request_id: str, policy: ToolPolicy) -> bool:
        approved = [e for e in self._request_events(request_id) if e.event == "approved"]
        approvers = set(approved[-1].detail.get("approvers", [])) if approved else set[str]()
        return len(approvers & self._config.reviewers) >= policy.required_approvals

    def _allowed_basis(self, request_id: str) -> str | None:
        for event in self._request_events(request_id):
            if event.event == "allowed":
                return event.detail.get("basis")
        return None

    def _allow(self, request_id: str, policy: ToolPolicy, basis: str) -> GateResult:
        self._record("allowed", request_id, tool=policy.name, tier=policy.tier,
                     detail={"basis": basis})
        return GateResult(request_id, "allowed")

    def _block(self, request_id: str, tool: str, tier: int | None, reason: str) -> GateResult:
        self._record("blocked", request_id, tool=tool, tier=tier, detail={"reason": reason})
        return GateResult(request_id, "blocked", reason)

    def _request_events(self, request_id: str) -> list[AuditEvent]:
        events = [e for e in self._audit.events() if e.request_id == request_id]
        if not events or events[0].event != "requested":
            raise ActionBlocked(f"unknown request {request_id}")
        return events

    def _record(
        self, event: str, request_id: str | None, *, tool: str | None = None,
        tier: int | None = None, action_digest: str | None = None, actor_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> bool:
        return self._audit.append(
            event, self._now(), request_id=request_id, tool=tool, tier=tier,
            action_digest=action_digest, actor_id=actor_id, detail=detail,
        )


def _state(events: list[AuditEvent]) -> Status:
    names = {e.event for e in events}
    for status in ("executed", "blocked", "rejected", "approved", "allowed"):
        if status in names:
            return status  # type: ignore[return-value]
    return "pending"


def _verdict(event: str) -> str:
    return "approve" if event == "approved" else "reject"


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None
