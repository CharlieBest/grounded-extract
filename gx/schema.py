"""Document types are data, not code: fields, tables and arithmetic rules in one YAML file."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

from .rules import Rule

BUILTIN = Path(__file__).parent / "schemas"
TYPES = ("string", "date", "money", "number")


@dataclass(frozen=True)
class Field:
    name: str
    type: str
    required: bool = False
    labels: tuple[str, ...] = ()
    labelled: bool = False  # the value must sit next to one of its labels
    hint: str = ""


@dataclass(frozen=True)
class Table:
    name: str
    columns: dict[str, Field]
    required: bool = False


@dataclass(frozen=True)
class Schema:
    name: str
    fields: dict[str, Field]
    tables: dict[str, Table] = field(default_factory=dict)
    rules: tuple[Rule, ...] = ()
    day_first: bool = True


def _fields(raw: dict) -> dict[str, Field]:
    out = {}
    for name, f in raw.items():
        if f.get("type") not in TYPES:
            raise ValueError(f"field {name}: type must be one of {', '.join(TYPES)}")
        labels = tuple(f.get("labels", ()))
        if f.get("labelled") and not labels:
            raise ValueError(f"field {name}: labelled needs a list of labels")
        out[name] = Field(name, f["type"], f.get("required", False), labels, f.get("labelled", False),
                          f.get("hint", ""))
    return out


def load(name_or_path: str) -> Schema:
    """A built-in name such as `invoice`, or a path ending in .yaml."""
    if name_or_path.endswith((".yaml", ".yml")):
        path = Path(name_or_path)
    elif re.fullmatch(r"\w+", name_or_path):
        path = BUILTIN / f"{name_or_path}.yaml"
    else:
        raise ValueError(f"bad schema name {name_or_path!r}")
    if not path.exists():
        raise ValueError(f"no such schema: {name_or_path}")
    raw = yaml.safe_load(path.read_text())
    tables = {n: Table(n, _fields(t["columns"]), t.get("required", False)) for n, t in raw.get("tables", {}).items()}
    fields = _fields(raw["fields"])
    rules = tuple(Rule(r["check"], r.get("each")) for r in raw.get("rules", ()))
    for r in rules:
        r.validate(fields, tables)
    return Schema(raw["name"], fields, tables, rules, raw.get("day_first", True))


NUMBER = re.compile(r"(?<![\w.,])\(?-?[£$€]?\s?-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\)?(?![\w]|[.,]\d)")
MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
DATE = re.compile(
    r"(?P<iso>\b\d{4}-\d{1,2}-\d{1,2}\b)"
    r"|(?P<num>\b\d{1,2}[/.\-]\d{1,2}[/.\-](?:\d{4}|\d{2})\b)"
    r"|(?P<dmy>\b\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}\.?,?\s+\d{4}\b)"
    r"|(?P<mdy>\b[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b)")


def parse_number(s) -> Decimal | None:
    """'£1,234.50' → 1234.50, '(12.00)' → -12.00. None if it is not clearly a number."""
    if isinstance(s, bool) or s is None:
        return None
    s = str(s).strip()
    neg = "-" in s or (s.startswith("(") and s.endswith(")"))
    digits = re.sub(r"[£$€\s()\-]|GBP|USD|EUR", "", s)
    if not re.fullmatch(r"(\d{1,3}(,\d{3})+|\d+)(\.\d+)?", digits):
        return None
    try:
        v = Decimal(digits.replace(",", ""))
    except InvalidOperation:
        return None
    return -v if neg else v


def find_numbers(text: str) -> list[Decimal]:
    return [n for m in NUMBER.finditer(text) if (n := parse_number(m.group())) is not None]


def find_dates(text: str, day_first: bool) -> list[date]:
    out = []
    for m in DATE.finditer(text):
        s = m.group()
        try:
            if m["iso"]:
                out.append(date(*map(int, s.split("-"))))
            elif m["num"]:
                a, b, y = map(int, re.split(r"[/.\-]", s))
                d, mo = (a, b) if day_first else (b, a)
                out.append(date(y + 2000 if y < 100 else y, mo, d))
            else:
                month = MONTHS[re.search(r"[A-Za-z]{3,}", s).group()[:3].lower()]
                day = int(re.search(r"\d{1,2}", s).group())
                out.append(date(int(s[-4:]), month, day))
        except (ValueError, KeyError):
            continue
    return out


def parse(value, f: Field):
    """Convert a model's JSON value to a Python one, or raise ValueError."""
    if f.type == "string":
        if not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip():
            raise ValueError("expected text")
        return str(value).strip()
    if f.type == "date":
        try:
            return datetime.strptime(str(value), "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("expected a date as YYYY-MM-DD") from None
    n = parse_number(value)
    if n is None:
        raise ValueError("expected a number")
    return n
