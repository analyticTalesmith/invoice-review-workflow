"""Risk-tiered autonomy policy (ADR 0010).

Tiers come from trusted configuration and are enforced at the tool boundary. Gated actions go to a
project-provided approval inbox and stay pending until trusted reviewers decide.
"""

from .audit import AuditEvent, AuditLog
from .canonical import canonical_json
from .config import (
    Graduation,
    PolicyConfig,
    PolicyConfigError,
    Tier,
    ToolPolicy,
    load_policy_config,
    parse_policy_config,
)
from .gate import ActionBlocked, GateMetrics, GateResult, PolicyGate
from .inbox import (
    ActorIdentity,
    ApprovalInbox,
    ReviewDecision,
    ReviewItem,
    SqliteInbox,
    os_account_identity,
)
from .key import load_or_create_digest_key

__all__ = [
    "ActionBlocked",
    "ActorIdentity",
    "ApprovalInbox",
    "AuditEvent",
    "AuditLog",
    "GateMetrics",
    "GateResult",
    "Graduation",
    "PolicyConfig",
    "PolicyConfigError",
    "PolicyGate",
    "ReviewDecision",
    "ReviewItem",
    "SqliteInbox",
    "Tier",
    "canonical_json",
    "ToolPolicy",
    "load_or_create_digest_key",
    "load_policy_config",
    "os_account_identity",
    "parse_policy_config",
]
