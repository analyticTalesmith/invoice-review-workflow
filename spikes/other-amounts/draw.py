# ruff: noqa: E501  (page HTML)
"""Draw invoices whose totals block holds amounts the reader has no field for.

    python spikes/other-amounts/draw.py <output_dir>

Five kinds, 8 pages each, seeded: two account statements with an earlier balance, two
agency invoices with a commission, and one with a deposit already paid. Each page's
arithmetic is right. Beside each PNG, a JSON file holds what was printed.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

VENDORS = (
    "Ninefold IT Support",
    "Harbor Lane Media",
    "Copperfield Print Works",
    "Tidewater Supply",
)
ITEMS = ("Network monitoring", "Site visit", "Display advertising", "Brochure printing",
         "Laptop setup", "Radio spots", "Paper stock", "Service plan")  # fmt: skip
PER_KIND = 8
STYLES = {
    "statement_box": ("Arial", "#1e3a8a"),
    "statement_list": ("Liberation Serif", "#14532d"),
    "commission_list": ("Liberation Sans", "#7c2d12"),
    "commission_box": ("Liberation Serif", "#4c1d95"),
    "deposit": ("Arial", "#0f766e"),
}


def money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"


def build(kind: str, index: int, rng: random.Random) -> dict[str, Any]:
    lines = [
        {"description": item, "qty": qty, "unit": unit, "amount": qty * unit}
        for item in rng.sample(ITEMS, rng.randint(2, 4))
        for qty, unit in [(rng.randint(1, 9), rng.randint(1500, 24000))]
    ]
    subtotal = sum(line["amount"] for line in lines)
    tax = (subtotal * 65 + 500) // 1000
    charges = subtotal + tax
    # (label, cents, part): "field" amounts have a place in today's schema, "other" do not.
    if kind.startswith("statement"):
        previous = rng.randint(20000, 300000)
        paid = rng.choice((0, previous // 2))
        due = previous - paid + charges
        names = (
            ("Previous balance", "Payments received", "New charges this invoice", "Account balance")
            if kind == "statement_box"
            else ("Balance forward", "Less payments", "Current charges", "Amount due")
        )
        sums = [("Subtotal", subtotal, "field"), ("Sales tax (6.5%)", tax, "field")]
        block = [(names[0], previous, "other"), (names[1], -paid, "other"),
                 (names[2], charges, "this_invoice"), (names[3], due, "amount_due")]  # fmt: skip
    elif kind.startswith("commission"):
        commission = subtotal * 15 // 100
        charges = due = subtotal - commission
        names = (
            ("Gross amount", "Agency commission (15%)", "Net amount")
            if kind == "commission_list"
            else ("Gross billing", "Less commission difference", "Net due")
        )
        sums, tax = [], 0
        block = [(names[0], subtotal, "field"), (names[1], -commission, "other"),
                 (names[2], due, "amount_due")]  # fmt: skip
    else:
        deposit = charges * 3 // 10
        due = charges - deposit
        sums = [("Subtotal", subtotal, "field"), ("Sales tax (6.5%)", tax, "field")]
        block = [("Invoice total", charges, "this_invoice"), ("Deposit received", -deposit, "other"),
                 ("Balance due", due, "amount_due")]  # fmt: skip
    return {
        "id": f"{kind}-{index}", "kind": kind, "vendor_name": rng.choice(VENDORS),
        "vendor_tax_id": f"00-{rng.randint(1000000, 9999999)}",
        "invoice_number": f"INV-{rng.randint(10000, 99999)}",
        "issue_date": "2026-03-02", "due_date": "2026-04-01", "lines": lines,
        "subtotal_cents": subtotal, "tax_cents": tax, "charges_cents": charges, "due_cents": due,
        "sums": sums, "block": block,
    }  # fmt: skip


def html(inv: dict[str, Any]) -> str:
    font, accent = STYLES[inv["kind"]]
    rows = "".join(
        f"<tr><td>{x['description']}</td><td class=n>{x['qty']}</td>"
        f"<td class=n>{money(x['unit'])}</td><td class=n>{money(x['amount'])}</td></tr>"
        for x in inv["lines"]
    )
    table = lambda name, amounts: f"<table class={name}>" + "".join(  # noqa: E731
        f"<tr><td>{label}</td><td class=n>{money(cents)}</td></tr>" for label, cents, _ in amounts
    ) + "</table>"  # fmt: skip
    boxed = inv["kind"].endswith("box")
    block, sums = table("box" if boxed else "sums", inv["block"]), table("sums", inv["sums"])
    top = block if inv["kind"] == "statement_box" else ""
    return f"""<!doctype html><meta charset=utf-8><style>
body{{font:18px "{font}",sans-serif;margin:60px;color:#111}}h1{{color:{accent};margin:0}}
.head{{display:flex;justify-content:space-between;border-bottom:3px solid {accent};padding-bottom:16px}}
table{{border-collapse:collapse}}td,th{{padding:8px 12px;text-align:left}}.n{{text-align:right}}
.items{{width:100%;margin:28px 0}}.items td,.items th{{border-bottom:1px solid #bbb}}
.sums{{margin-left:auto;width:430px}}.box{{margin:20px 0 0 auto;width:430px;border:2px solid {accent}}}
.box tr:last-child,.sums:last-child tr:last-child{{font-weight:bold}}</style>
<div class=head><div><h1>{inv["vendor_name"]}</h1>EIN {inv["vendor_tax_id"]}</div>
<div>Invoice # {inv["invoice_number"]}<br>Invoice date {inv["issue_date"]}<br>Due date {inv["due_date"]}</div></div>
{top}<table class=items><tr><th>Description<th class=n>Qty<th class=n>Unit price<th class=n>Amount</tr>{rows}</table>
{sums}{"" if top else block}"""


def main(output_dir: str) -> None:
    output, rng = Path(output_dir), random.Random(731)
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1200, "height": 1100})
        for kind in STYLES:
            for index in range(PER_KIND):
                invoice = build(kind, index, rng)
                page.set_content(html(invoice))
                page.screenshot(path=output / f"{invoice['id']}.png")
                (output / f"{invoice['id']}.json").write_text(json.dumps(invoice, indent=1))
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1])
