"""Made-up invoices with known answers, and the mistakes models make on them.

This measures the *checker*, not a model: start from a perfect extraction, plant one
realistic mistake, and see whether verification notices.
"""

import copy
import random
from datetime import date, timedelta
from decimal import Decimal

SUPPLIERS = ["Mersey Fine Wines Ltd", "Pennine Catering Supplies", "Harbour Street Bakery", "Northgate Linen Co",
             "Copperfield Glassware Ltd", "Ribble Valley Produce"]
CUSTOMERS = ["The Copper Lantern", "Albert Dock Social", "Foundry Lane Kitchen", "The Velvet Finch"]
ITEMS = [("House red 75cl", "7.40"), ("Linen napkins (pack 50)", "18.25"), ("Sourdough loaf 800g", "3.10"),
         ("Rapeseed oil 20L", "31.99"), ("Pint glasses x48", "42.50"), ("Vine tomatoes 5kg", "11.75"),
         ("Oat milk 1L", "1.65"), ("Blue roll 6pk", "9.80"), ("Dry-aged beef 1kg", "24.60")]


def money(x: Decimal) -> str:
    return f"£{x:,.2f}"


def make(rng: random.Random) -> tuple[str, dict]:
    """One invoice as text, and the correct extraction for it."""
    layout = rng.randrange(4)
    issued = date(2026, 1, 1) + timedelta(days=rng.randrange(330))
    due = issued + timedelta(days=rng.choice([0, 14, 30]))
    fmt = [lambda d: d.strftime("%d/%m/%Y"), lambda d: f"{d.day} {d.strftime('%B %Y')}",
           lambda d: d.isoformat(), lambda d: d.strftime("%d.%m.%y")][layout]
    supplier, customer = rng.choice(SUPPLIERS), rng.choice(CUSTOMERS)
    number, account = f"INV-{rng.randrange(10000, 99999)}", f"AC{rng.randrange(1000, 9999)}"
    po = f"PO-{rng.randrange(1000, 9999)}" if rng.random() < 0.6 else None
    lines, rows = [], []
    for desc, price in rng.sample(ITEMS, rng.randint(2, 6)):
        q, p = rng.randint(1, 60), Decimal(price)
        row = [f"{desc}  {q}  {money(p)}  {money(p * q)}", f"{desc} | {q} | {p} | {p * q:,.2f}",
               f"{desc:<28}{q:>5}{p:>10}{p * q:>12,.2f}", f"{q} x {desc} @ {money(p)} = {money(p * q)}"][layout]
        rows.append(row)
        lines.append({"description": desc, "quantity": q, "unit_price": str(p), "amount": str(p * q), "quote": row})
    sub = sum(Decimal(x["amount"]) for x in lines)
    vat = (sub * Decimal("0.2")).quantize(Decimal("0.01"))
    label_po = ["PO number", "Your ref", "Purchase order", "PO number"][layout]
    q_no, q_issue, q_due = f"Invoice no: {number}", f"Date: {fmt(issued)}", f"Payment due: {fmt(due)}"
    q_sub, q_vat, q_total = f"Subtotal {money(sub)}", f"VAT at 20% {money(vat)}", f"Total due {money(sub + vat)}"
    head = [supplier, "Unit 4, Canal Road, Liverpool L3", "", "INVOICE", q_no, q_issue, q_due,
            f"Account: {account}", *([f"{label_po}: {po}"] if po else []), "", f"Bill to: {customer}", ""]
    if layout in (1, 3):
        head = [*head[3:], f"From: {supplier}", ""]
    text = "\n".join([*head, *rows, "", q_sub, q_vat, q_total, "", "Thank you for your business."])

    def f(v, q):
        return {"value": v, "quote": q}

    return text, {"fields": {
        "invoice_number": f(number, q_no), "issue_date": f(issued.isoformat(), q_issue),
        "due_date": f(due.isoformat(), q_due), "supplier": f(supplier, supplier), "customer": f(customer, customer),
        "po_number": f(po, f"{label_po}: {po}") if po else f(None, None),
        "subtotal": f(str(sub), q_sub), "vat": f(str(vat), q_vat), "total": f(str(sub + vat), q_total)},
        "tables": {"lines": lines}}


def _swap_digits(s: str, rng) -> str:
    spots = [i for i in range(len(s) - 1) if s[i].isdigit() and s[i + 1].isdigit() and s[i] != s[i + 1]]
    i = rng.choice(spots)
    return s[:i] + s[i + 1] + s[i] + s[i + 2:]


# Each returns False when it does not apply to this invoice.
def digits_swapped(x, text, rng):
    c = x["fields"]["total"]
    c["value"] = _swap_digits(c["value"], rng)


def digits_swapped_everywhere(x, text, rng):
    """The model misreads the page, so its quote is wrong too."""
    c = x["fields"]["invoice_number"]
    if len(set(c["value"][4:])) == 1:
        return False
    bad = c["value"][:4] + _swap_digits(c["value"][4:], rng)
    c["quote"], c["value"] = c["quote"].replace(c["value"], bad), bad


def subtotal_as_total(x, text, rng):
    x["fields"]["total"] = dict(x["fields"]["subtotal"])


def day_month_swapped(x, text, rng):
    c = x["fields"]["issue_date"]
    y, m, d = c["value"].split("-")
    if int(d) > 12 or d == m:
        return False
    c["value"] = f"{y}-{d}-{m}"


def line_dropped(x, text, rng):
    x["tables"]["lines"].pop(rng.randrange(len(x["tables"]["lines"])))


def line_repeated(x, text, rng):
    x["tables"]["lines"].append(copy.deepcopy(rng.choice(x["tables"]["lines"])))


def field_skipped(x, text, rng):
    if x["fields"]["po_number"]["value"] is None:
        return False
    x["fields"]["po_number"] = {"value": None, "quote": None}


def value_invented(x, text, rng):
    if x["fields"]["po_number"]["value"] is not None:
        return False
    x["fields"]["po_number"] = {"value": "PO-4471", "quote": "PO number: PO-4471"}


def sums_made_to_fit(x, text, rng):
    """A line is misread and the totals are quietly adjusted to match."""
    line = rng.choice(x["tables"]["lines"])
    line["quantity"] += 1
    line["amount"] = str(Decimal(line["amount"]) + Decimal(line["unit_price"]))
    f = x["fields"]
    sub = Decimal(f["subtotal"]["value"]) + Decimal(line["unit_price"])
    f["subtotal"]["value"], f["total"]["value"] = str(sub), str(sub + Decimal(f["vat"]["value"]))


def dates_swapped(x, text, rng):
    f = x["fields"]
    if f["issue_date"]["value"] == f["due_date"]["value"]:
        return False
    f["issue_date"], f["due_date"] = f["due_date"], f["issue_date"]


def wrong_reference(x, text, rng):
    """The account number, really on the page, is returned as the PO number."""
    if x["fields"]["po_number"]["value"] is not None:
        return False
    quote = next(row for row in text.splitlines() if row.startswith("Account"))
    x["fields"]["po_number"] = {"value": quote.split()[-1], "quote": quote}


def parties_swapped(x, text, rng):
    f = x["fields"]
    f["supplier"], f["customer"] = f["customer"], f["supplier"]


MISTAKES = {
    "Digits swapped in the total": digits_swapped,
    "Invoice number misread, quote misread too": digits_swapped_everywhere,
    "Subtotal returned as total": subtotal_as_total,
    "Day and month swapped": day_month_swapped,
    "Line item dropped": line_dropped,
    "Line item repeated": line_repeated,
    "PO number on the page but skipped": field_skipped,
    "PO number invented": value_invented,
    "Line misread, totals adjusted to fit": sums_made_to_fit,
    "Issue and due dates swapped": dates_swapped,
    "Account number returned as PO number": wrong_reference,
    "Supplier and customer swapped": parties_swapped,
}


def bench(n: int = 1000, seed: int = 0) -> dict:
    from .schema import load
    from .verify import verify

    schema, rng = load("invoice"), random.Random(seed)
    docs = [make(rng) for _ in range(n)]
    out = {"documents": n, "seed": seed, "false_alarms": sum(bool(verify(x, t, schema).issues) for t, x in docs),
           "mistakes": {}}
    for name, plant in MISTAKES.items():
        tried = caught = 0
        kinds: dict[str, int] = {}
        for text, truth in docs:
            x = copy.deepcopy(truth)
            if plant(x, text, rng) is False:
                continue
            tried += 1
            found = {i.kind for i in verify(x, text, schema).issues}
            caught += bool(found)
            for k in found:
                kinds[k] = kinds.get(k, 0) + 1
        out["mistakes"][name] = {"planted": tried, "caught": caught, "by": kinds}
    return out
