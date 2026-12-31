import type { Reading } from "./api";
import { money, toCents } from "./money";

type Line = Reading["line_items"][number];

export const TAX_CATEGORY_LABELS: Record<Line["tax_category"], string> = {
  standard: "Taxed",
  reduced: "Reduced rate",
  exempt: "Tax exempt",
};

const COLUMN_LABELS: Record<string, string> = {
  qty: "quantity",
  unit_price_cents: "unit price",
  amount_cents: "amount",
  tax_category: "tax mark",
};

/** "line_items.0.qty" in words, or null when the name is not a line's. */
export function lineLabel(name: string): string | null {
  const match = /^line_items\.(\d+)\.(\w+)$/.exec(name);
  return match ? `Line ${Number(match[1]) + 1} ${COLUMN_LABELS[match[2]!] ?? match[2]}` : null;
}

/** Dollars as the vision model read them, for checking an arithmetic flag by eye. */
function dollars(value: number | null): string {
  return value === null ? "unread" : money(Math.round(value * 100));
}

/** Every line and amount read from the page. While the invoice waits for review, each line's
 * values can be corrected in place; an edit back to the value read is no edit. */
export function LineItems(props: {
  reading: Reading;
  corrected: string[];
  edits: Record<string, string>;
  onEdit: (name: string, text: string | null) => void;
  editable: boolean;
  open: boolean;
}) {
  const { reading, corrected, edits, onEdit, editable } = props;

  function amountCell(at: number, column: string, value: string) {
    const name = `line_items.${at}.${column}`;
    const cents = column.endsWith("_cents");
    if (!editable) return <td className={cellClass(name)}>{value || "unread"}</td>;
    const same = (text: string) =>
      cents ? toCents(text) !== null && toCents(text) === toCents(value) : text.trim() === value;
    return (
      <td className={cellClass(name)}>
        <input
          aria-label={lineLabel(name)!}
          inputMode={cents ? "decimal" : "numeric"}
          value={edits[name] ?? value}
          placeholder="unread"
          onChange={(e) => onEdit(name, same(e.target.value) || e.target.value === value ? null : e.target.value)}
        />
      </td>
    );
  }

  function cellClass(name: string): string {
    return `value${name in edits ? " edited" : corrected.includes(name) ? " corrected" : ""}`;
  }

  const plain = (value: number | null) =>
    value === null ? "" : money(Math.round(value * 100)).replace("$", "");
  const summary: [string, number | null][] = [
    ["Subtotal", reading.subtotal],
    ...reading.taxes.map((tax): [string, number | null] => [
      tax.label?.includes("%") ? tax.label : `${tax.label ?? "Tax"} (${tax.rate_percent ?? "?"}%)`,
      tax.amount,
    ]),
  ];
  if (reading.shipping !== null) summary.push(["Shipping", reading.shipping]);
  if (reading.discount !== null) summary.push(["Discount", reading.discount]);
  summary.push(["Total", reading.total]);

  return (
    <details className="amounts" open={props.open}>
      <summary>Line items and amounts ({reading.line_items.length} lines)</summary>
      {editable && (
        <p className="muted">
          Compare each line with the page, and change any value that was misread.
        </p>
      )}
      <div className="scroll">
        <table className="fields lines">
          <thead>
            <tr>
              <th scope="col">Line</th>
              <th scope="col">Quantity</th>
              <th scope="col">Unit price ($)</th>
              <th scope="col">Amount ($)</th>
              <th scope="col">Tax mark</th>
            </tr>
          </thead>
          <tbody>
            {reading.line_items.map((line, i) => {
              const mark = `line_items.${i}.tax_category`;
              return (
                <tr key={i}>
                  <th scope="row">{line.description ?? `Line ${i + 1}`}</th>
                  {amountCell(i, "qty", line.qty === null ? "" : String(line.qty))}
                  {amountCell(i, "unit_price_cents", plain(line.unit_price))}
                  {amountCell(i, "amount_cents", plain(line.amount))}
                  <td className={cellClass(mark)}>
                    {editable ? (
                      <select
                        aria-label={lineLabel(mark)!}
                        value={edits[mark] ?? line.tax_category}
                        onChange={(e) =>
                          onEdit(mark, e.target.value === line.tax_category ? null : e.target.value)
                        }
                      >
                        {Object.entries(TAX_CATEGORY_LABELS).map(([value, label]) => (
                          <option key={value} value={value}>{label}</option>
                        ))}
                      </select>
                    ) : (
                      TAX_CATEGORY_LABELS[line.tax_category]
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            {summary.map(([label, value], i) => (
              <tr key={i}>
                <th scope="row" colSpan={3}>{label}</th>
                <td className="value">{dollars(value)}</td>
                <td />
              </tr>
            ))}
          </tfoot>
        </table>
      </div>
    </details>
  );
}
