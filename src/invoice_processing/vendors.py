"""The vendor list and each vendor's billing cycle (ADR 0021): a settings file that the
reviewer edits in the app.

``config/vendors.json`` is the starting list. The first change in the app writes the whole
list to the working folder, and the server uses that copy from then on. A list the checks
could not use is refused as a whole.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal, cast, get_args

from invoice_processing.checks import vendor_key
from invoice_processing.reconcile import normalize_vendor_name

Billing = Literal["monthly", "quarterly"]
NAME_LIMIT = 100


class VendorsError(ValueError):
    """The vendor list is malformed; the message says which entry and why."""


@dataclass(frozen=True)
class Vendor:
    name: str
    billing: Billing | None  # how often a recurring vendor bills; None when it does not


def load_vendors(path: Path) -> tuple[Vendor, ...]:
    return parse_vendors(json.loads(path.read_text(encoding="utf-8")))


def save_vendors(path: Path, vendors: Sequence[Vendor]) -> None:
    """Replace the file in one step, so a crash never leaves half a list."""
    partial = path.with_suffix(".tmp")
    document = {"vendors": [asdict(vendor) for vendor in vendors]}
    partial.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(partial, path)


def parse_vendors(raw: object) -> tuple[Vendor, ...]:
    document = cast("dict[str, object]", raw) if isinstance(raw, dict) else {}
    rows = document.get("vendors")
    if set(document) != {"vendors"} or not isinstance(rows, list):
        raise VendorsError('expected one "vendors" list')
    vendors: list[Vendor] = []
    seen: set[str] = set()
    for position, row in enumerate(cast("list[object]", rows), start=1):
        vendor = _vendor(row, position)
        if vendor_key(vendor.name) in seen:
            raise VendorsError(f"{vendor.name} is listed twice")
        seen.add(vendor_key(vendor.name))
        vendors.append(vendor)
    return tuple(vendors)


def _vendor(raw: object, position: int) -> Vendor:
    row = cast("dict[str, object]", raw) if isinstance(raw, dict) else {}
    if set(row) != {"name", "billing"}:
        raise VendorsError(f"vendor {position} must have a name and a billing cycle")
    name, billing = row["name"], row["billing"]
    if not isinstance(name, str) or not name.strip():
        raise VendorsError(f"vendor {position} needs a name")
    name = " ".join(name.split())
    if len(name) > NAME_LIMIT:
        raise VendorsError(f"vendor {position}: a name can have at most {NAME_LIMIT} characters")
    if normalize_vendor_name(name) != name:
        # The reader takes what follows as an address, so the name would never match a page.
        raise VendorsError(f"{name}: leave out the dash or bar and what follows it")
    if billing is not None and billing not in get_args(Billing):
        raise VendorsError(f"{name}: billing must be monthly, quarterly or not recurring")
    return Vendor(name, cast("Billing | None", billing))


def vendor_changes(before: Sequence[Vendor], after: Sequence[Vendor]) -> list[tuple[str, str]]:
    """Each vendor that differs between two lists, with what changed in words."""

    def cycle(billing: str | None) -> str:
        return billing or "not recurring"

    old, new = {v.name: v.billing for v in before}, {v.name: v.billing for v in after}
    changes: list[tuple[str, str]] = []
    for name in sorted(old.keys() | new.keys(), key=str.casefold):
        if name not in new:
            changes.append((name, "removed"))
        elif name not in old:
            billing = new[name]
            changes.append((name, f"added, billed {billing}" if billing else "added"))
        elif old[name] != new[name]:
            changes.append((name, f"billing changed from {cycle(old[name])} to {cycle(new[name])}"))
    return changes
