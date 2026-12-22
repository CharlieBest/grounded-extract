"""Checks a model's extraction against the document, without asking a model.

The model must return each value with the text it came from. Then:
  type      the value parses as what the schema says it is
  grounding the quoted text is on the page, and the value really follows from it
  missing   nothing required, or visibly labelled on the page, was left out
  rule      the arithmetic adds up
"""

import re
import unicodedata
from dataclasses import asdict, dataclass

from .schema import Field, Schema, find_dates, find_numbers, parse


@dataclass(frozen=True)
class Issue:
    path: str      # "total" or "lines[2].amount"
    kind: str      # type | grounding | missing | rule
    message: str


@dataclass
class Result:
    values: dict
    tables: dict[str, list[dict]]
    quotes: dict[str, str]
    issues: list[Issue]

    @property
    def status(self) -> str:
        return "review" if self.issues else "auto"

    def to_json(self) -> dict:
        def plain(v):
            return v if v is None or isinstance(v, str) else str(v)

        return {"status": self.status,
                "values": {k: plain(v) for k, v in self.values.items()},
                "tables": {t: [{k: plain(v) for k, v in r.items()} for r in rows] for t, rows in self.tables.items()},
                "quotes": self.quotes, "issues": [asdict(i) for i in self.issues]}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-"})
    return re.sub(r"\s+", " ", s).strip().casefold()


def contains(haystack: str, needle: str) -> bool:
    """Whole-token match, so '12.00' is not found inside '112.00' or '12.005'."""
    if not needle:
        return False
    return re.search(r"(?<![\w])(?<!\d[.,])" + re.escape(needle) + r"(?![\w])(?![.,]\d)", haystack) is not None


def _supported(value, quote: str, f: Field, day_first: bool) -> bool:
    if f.type == "string":
        return contains(norm(quote), norm(value))
    if f.type == "date":
        return value in find_dates(quote, day_first)
    return value in find_numbers(quote)


def _beside_label(page: str, quote: str, f: Field) -> bool:
    """The label is in the quote, or just before it (forms often print it on the line above)."""
    at = page.find(quote)
    nearby = page[max(0, at - 40):at] + quote
    return any(norm(x) in nearby for x in f.labels)


def verify(raw: dict, text: str, schema: Schema) -> Result:
    page = norm(text)
    issues: list[Issue] = []
    quotes: dict[str, str] = {}
    raw = raw if isinstance(raw, dict) else {}

    def check(path: str, f: Field, value, quote):
        if value is None or value == "":
            if f.required:
                issues.append(Issue(path, "missing", "required but not extracted"))
            else:
                seen = next((x for x in f.labels if contains(page, norm(x))), None)
                if seen:
                    issues.append(Issue(path, "missing", f"nothing extracted, but the page mentions {seen!r}"))
            return None
        try:
            v = parse(value, f)
        except ValueError as e:
            issues.append(Issue(path, "type", f"{e}, got {value!r}"))
            return None
        if not isinstance(quote, str) or not quote.strip():
            issues.append(Issue(path, "grounding", "no source text given"))
        elif not contains(page, norm(quote)):
            issues.append(Issue(path, "grounding", f"source text is not in the document: {quote!r}"))
        else:
            quotes[path] = quote
            if not _supported(v, quote, f, schema.day_first):
                issues.append(Issue(path, "grounding", f"{value!r} does not follow from {quote!r}"))
            elif f.labelled and not _beside_label(page, norm(quote), f):
                issues.append(Issue(path, "grounding", f"{quote!r} is not next to a label such as {f.labels[0]!r}"))
        return v

    given = raw.get("fields") if isinstance(raw.get("fields"), dict) else {}
    values = {}
    for name, f in schema.fields.items():
        cell = given.get(name)
        cell = cell if isinstance(cell, dict) else {"value": cell}
        values[name] = check(name, f, cell.get("value"), cell.get("quote"))

    tables = {}
    given_tables = raw.get("tables") if isinstance(raw.get("tables"), dict) else {}
    for name, t in schema.tables.items():
        rows = given_tables.get(name)
        rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        if t.required and not rows:
            issues.append(Issue(name, "missing", "no rows extracted"))
        seen: dict[str, int] = {}
        tables[name] = []
        for i, r in enumerate(rows):
            quote = r.get("quote")
            tables[name].append({c: check(f"{name}[{i}].{c}", f, r.get(c), quote) for c, f in t.columns.items()})
            if isinstance(quote, str) and quote.strip():
                q = norm(quote)
                seen[q] = seen.get(q, 0) + 1
                if 0 < page.count(q) < seen[q]:
                    issues.append(Issue(f"{name}[{i}]", "grounding", "the same line was extracted twice"))

    for rule in schema.rules:
        for row, msg in rule.run(values, tables):
            path = f"{rule.each}[{row}]" if row is not None else ", ".join(sorted(rule.names()))
            issues.append(Issue(path, "rule", msg))
    return Result(values, tables, quotes, issues)
