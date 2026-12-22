import copy
import json
import random
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gx.extract import ModelError, extract, parse_reply, read_document
from gx.rules import Rule
from gx.schema import find_dates, find_numbers, load, parse_number
from gx.synth import MISTAKES, bench, make
from gx.verify import verify

INVOICE = load("invoice")


@pytest.fixture
def doc():
    return make(random.Random(1))


def kinds(x, text, schema=INVOICE):
    return {(i.path, i.kind) for i in verify(x, text, schema).issues}


@pytest.mark.parametrize("s,want", [
    ("£1,234.50", "1234.50"), ("(12.00)", "-12.00"), ("-£5", "-5"), ("£ 99", "99"), (7, "7"),
    ("1,23", None), ("12.3.4", None), ("abc", None), ("", None), (None, None), (True, None)])
def test_parse_number(s, want):
    assert parse_number(s) == (Decimal(want) if want else None)


def test_numbers_and_dates_in_text():
    assert find_numbers("2 x Oil 20L @ £31.99 = £1,063.98") == [Decimal(2), Decimal("31.99"), Decimal("1063.98")]
    assert find_dates("03/04/2026", True) == [date(2026, 4, 3)]
    assert find_dates("03/04/2026", False) == [date(2026, 3, 4)]
    assert find_dates("3rd April 2026, Apr 3, 2026, 2026-04-03, 3.4.26", True) == [date(2026, 4, 3)] * 4
    assert find_dates("31/02/2026 and 5 Smarch 2026", True) == []


def test_correct_extractions_pass_and_mistakes_are_caught():
    out = bench(150, seed=9)
    assert out["false_alarms"] == 0
    missed = {name for name, m in out["mistakes"].items() if m["caught"] < m["planted"]}
    assert missed == {"Supplier and customer swapped"}  # the known blind spot, documented in the README
    assert len(out["mistakes"]) == len(MISTAKES)


def test_number_inside_a_bigger_number_is_not_support(doc):
    text, x = doc
    total = x["fields"]["total"]["value"]
    x["fields"]["total"] = {"value": total[1:], "quote": total[1:]}
    assert ("total", "grounding") in kinds(x, text)


def test_label_may_be_on_the_line_above():
    text, x = make(random.Random(1))
    n = x["fields"]["invoice_number"]
    text = text.replace(n["quote"], f"Invoice no:\n{n['value']}")
    n["quote"] = n["value"]
    assert not kinds(x, text)
    assert ("invoice_number", "grounding") in kinds(x, text.replace("Invoice no:", "Account:"))


def test_formatting_differences_are_not_errors(doc):
    text, x = doc
    text = text.replace("The ", "THE  ").replace("Ltd", "Ltd\u00a0")
    assert not kinds(x, text)


@pytest.mark.parametrize("raw", [None, [], {}, {"fields": 3, "tables": []}, {"fields": {"total": [1]}},
                                 {"tables": {"lines": [None, 4]}}, {"fields": {"total": {"value": {}, "quote": 1}}}])
def test_garbage_goes_to_review_without_crashing(raw):
    assert verify(raw, "text", INVOICE).status == "review"


def test_identical_lines_on_the_page_are_allowed():
    s = load("delivery_note")
    text = "Delivery note: D1\nDate 2026-04-03\nAcme\nMilk 2\nMilk 2\nTotal cases 4"

    def f(v, q):
        return {"value": v, "quote": q}

    row = {"description": "Milk", "cases": 2, "quote": "Milk 2"}
    x = {"fields": {"note_number": f("D1", "Delivery note: D1"), "delivery_date": f("2026-04-03", "Date 2026-04-03"),
                    "supplier": f("Acme", "Acme"), "total_cases": f(4, "Total cases 4")},
         "tables": {"items": [row, dict(row)]}}
    assert not kinds(x, text, s)
    x["tables"]["items"].append(dict(row))
    assert {("items[2]", "grounding"), ("items, total_cases", "rule")} <= kinds(x, text, s)


@pytest.mark.parametrize("check", ["__import__('os').system('x') == 1", "total.real == 1", "total", "a == b == c",
                                   "nope == total", "sum(lines.nope) == total", "sum(total) == 1", "[1][0] == total",
                                   "total == 'x'", "total ** 2 == 1"])
def test_rules_cannot_run_code_or_use_unknown_names(check):
    with pytest.raises(ValueError):
        Rule(check).validate(INVOICE.fields, INVOICE.tables)


class Script:
    def __init__(self, *replies):
        self.replies, self.seen = list(replies), []

    def __call__(self, messages):
        self.seen.append(copy.deepcopy(messages))
        return self.replies.pop(0)


def test_repair_is_told_what_failed_and_can_fix_it(doc):
    text, good = doc
    bad = copy.deepcopy(good)
    bad["tables"]["lines"].pop()
    llm = Script(json.dumps(bad), "```json\n" + json.dumps(good) + "\n```")
    result, calls = extract(text, INVOICE, llm)
    assert (result.status, calls) == ("auto", 2)
    assert "sum(lines.amount) == subtotal fails" in llm.seen[1][-1]["content"]


def test_a_worse_repair_is_discarded(doc):
    text, x = doc
    x["fields"]["po_number"] = {"value": "PO-1", "quote": "PO-1"}
    result, calls = extract(text, INVOICE, Script(json.dumps(x), "sorry, I can't"))
    assert calls == 2 and len(result.issues) == 1


def test_parse_reply():
    assert parse_reply('Here: {"fields": {}} done') == {"fields": {}}
    assert parse_reply("{broken") == parse_reply("none") == parse_reply("[1]") == {}


def test_llm_errors_are_reported():
    import httpx

    from gx.extract import LLM
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(ModelError):
        LLM("http://x/v1", client=client)([])


def test_pdf():
    text = read_document("examples/invoice.pdf")
    x = json.loads(Path("examples/invoice.json").read_text(encoding="utf-8"))
    assert verify(x, text, INVOICE).status == "auto"
