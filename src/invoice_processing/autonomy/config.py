"""Trusted policy configuration: tiers per tool, reviewers and graduation thresholds."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any


class PolicyConfigError(ValueError):
    """The policy configuration is malformed or asks for something policy forbids."""


class Tier(IntEnum):
    AUTONOMOUS = 0
    UNDOABLE = 1
    OPT_IN = 2
    HUMAN_APPROVAL = 3
    TWO_APPROVERS = 4


@dataclass(frozen=True)
class Graduation:
    """Evidence a Tier 2 tool needs before a user's consent lets it run without review.

    Reviewers must have approved at least ``min_approval_precision`` of ``min_reviewed`` real
    items, and caught at least ``min_seeded_catch_rate`` of ``min_seeded`` planted known-bad items,
    so rubber-stamping cannot earn autonomy.
    """

    min_reviewed: int
    min_approval_precision: float
    min_seeded: int
    min_seeded_catch_rate: float


@dataclass(frozen=True)
class ToolPolicy:
    name: str
    tier: Tier
    graduation: Graduation | None = None

    @property
    def required_approvals(self) -> int:
        return 2 if self.tier == Tier.TWO_APPROVERS else 1


@dataclass(frozen=True)
class PolicyConfig:
    tools: Mapping[str, ToolPolicy]
    reviewers: frozenset[str]


def load_policy_config(path: Path) -> PolicyConfig:
    """Read policy from a trusted file chosen by the composition root, never by an agent."""
    return parse_policy_config(json.loads(path.read_text(encoding="utf-8")))


def parse_policy_config(raw: object) -> PolicyConfig:
    document = _object(raw, "policy", required={"tools"}, optional={"reviewers"})
    reviewers = document.get("reviewers", [])
    if not isinstance(reviewers, list) or not all(
        isinstance(reviewer, str) and reviewer for reviewer in reviewers  # pyright: ignore[reportUnknownVariableType]
    ):
        raise PolicyConfigError("reviewers must be a list of non-empty identity strings")
    tools = _object(document["tools"], "tools")
    return PolicyConfig(
        tools=MappingProxyType({name: _tool(name, spec) for name, spec in tools.items()}),
        reviewers=frozenset(reviewers),  # pyright: ignore[reportUnknownArgumentType]
    )


def _tool(name: str, raw: object) -> ToolPolicy:
    spec = _object(raw, f"tool {name!r}", required={"tier"}, optional={"graduation"})
    tier = spec["tier"]
    if type(tier) is not int or not 0 <= tier <= 4:
        raise PolicyConfigError(f"tool {name!r}: tier must be an integer from 0 to 4")
    graduation = None
    if "graduation" in spec:
        if tier != Tier.OPT_IN:
            raise PolicyConfigError(f"tool {name!r}: only Tier 2 tools can graduate")
        graduation = _graduation(name, spec["graduation"])
    return ToolPolicy(name, Tier(tier), graduation)


def _graduation(name: str, raw: object) -> Graduation:
    keys = {"min_reviewed", "min_approval_precision", "min_seeded", "min_seeded_catch_rate"}
    spec = _object(raw, f"tool {name!r} graduation", required=keys, optional=set())
    for key in ("min_reviewed", "min_seeded"):
        if type(spec[key]) is not int or spec[key] < 1:
            raise PolicyConfigError(f"tool {name!r}: {key} must be a positive integer")
    for key in ("min_approval_precision", "min_seeded_catch_rate"):
        if type(spec[key]) not in (int, float) or not 0 < spec[key] <= 1:
            raise PolicyConfigError(f"tool {name!r}: {key} must be in (0, 1]")
    return Graduation(
        spec["min_reviewed"], float(spec["min_approval_precision"]),
        spec["min_seeded"], float(spec["min_seeded_catch_rate"]),
    )


def _object(
    raw: object,
    label: str,
    required: frozenset[str] | set[str] = frozenset(),
    optional: frozenset[str] | set[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(raw, dict) or not all(isinstance(key, str) for key in raw):  # pyright: ignore[reportUnknownVariableType]
        raise PolicyConfigError(f"{label} must be an object")
    document: dict[str, Any] = raw  # pyright: ignore[reportUnknownVariableType]
    missing = set(required) - document.keys()
    if missing:
        raise PolicyConfigError(f"{label} is missing {sorted(missing)}")
    if optional is not None:
        unknown = document.keys() - set(required) - set(optional)
        if unknown:
            raise PolicyConfigError(f"{label} has unknown keys {sorted(unknown)}")
    return document
