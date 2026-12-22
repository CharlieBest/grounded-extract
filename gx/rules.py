"""Arithmetic rules such as `subtotal + vat == total`.

Expressions are parsed with `ast` and walked by hand. Only names, numbers, + - * /,
one comparison and sum(table.column) exist, so a schema file cannot run code.
"""

import ast
import operator as op
from dataclasses import dataclass
from decimal import Decimal, DivisionByZero, InvalidOperation

OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv}
COMPARE = {ast.Eq: op.eq, ast.GtE: op.ge, ast.LtE: op.le, ast.Gt: op.gt, ast.Lt: op.lt}
PENNY = Decimal("0.01")


class Missing(Exception):
    """A value the rule needs is absent, so the rule cannot be judged."""


@dataclass(frozen=True)
class Rule:
    check: str
    each: str | None = None

    def _tree(self) -> ast.Compare:
        tree = ast.parse(self.check, mode="eval").body
        if not (isinstance(tree, ast.Compare) and len(tree.ops) == 1 and type(tree.ops[0]) in COMPARE):
            raise ValueError(f"rule {self.check!r}: must be a single comparison")
        return tree

    def names(self) -> set[str]:
        """Fields and tables the rule reads, so a failure can point at them."""
        return {n.id for n in ast.walk(self._tree()) if isinstance(n, ast.Name)} - {"sum"} | (
            {self.each} if self.each else set())

    def validate(self, fields, tables) -> None:
        """Fail when the schema loads, not halfway through a batch of documents."""
        if self.each and self.each not in tables:
            raise ValueError(f"rule {self.check!r}: no table {self.each!r}")
        scope = set(tables[self.each].columns) if self.each else set(fields)
        tree = self._tree()

        def visit(n):
            if isinstance(n, ast.BinOp) and type(n.op) in OPS:
                visit(n.left)
                visit(n.right)
                return
            number = isinstance(n, ast.Constant) and type(n.value) in (int, float)
            known = isinstance(n, ast.Name) and n.id in scope
            column = (_is_sum(n) and n.args[0].value.id in tables
                      and n.args[0].attr in tables[n.args[0].value.id].columns)
            if not (number or known or column):
                raise ValueError(f"rule {self.check!r}: {ast.unparse(n)!r} is not allowed or not defined")

        visit(tree.left)
        visit(tree.comparators[0])

    def run(self, values: dict, tables: dict[str, list[dict]]) -> list[tuple[int | None, str]]:
        """Returns (row, message) for each failure."""
        rows = enumerate(tables.get(self.each) or []) if self.each else [(None, values)]
        out = []
        for i, scope in rows:
            try:
                msg = self._judge(scope, tables)
            except (Missing, DivisionByZero, InvalidOperation):
                continue
            if msg:
                out.append((i, msg))
        return out

    def _judge(self, scope, tables) -> str | None:
        t = self._tree()
        a, b = _eval(t.left, scope, tables), _eval(t.comparators[0], scope, tables)
        if isinstance(t.ops[0], ast.Eq) and isinstance(a, Decimal) and isinstance(b, Decimal):
            ok = abs(a - b) <= PENNY  # suppliers round each line
        else:
            ok = COMPARE[type(t.ops[0])](a, b)
        return None if ok else f"{self.check} fails: {_show(a)} vs {_show(b)}"


def _show(v) -> str:
    return f"{v:.2f}" if isinstance(v, Decimal) else str(v)


def _is_sum(n) -> bool:
    return (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "sum" and len(n.args) == 1
            and not n.keywords and isinstance(n.args[0], ast.Attribute) and isinstance(n.args[0].value, ast.Name))


def _eval(n, scope, tables):
    if isinstance(n, ast.Constant):
        return Decimal(str(n.value))
    if isinstance(n, ast.Name):
        if scope.get(n.id) is None:
            raise Missing(n.id)
        return scope[n.id]
    if isinstance(n, ast.BinOp):
        return OPS[type(n.op)](_eval(n.left, scope, tables), _eval(n.right, scope, tables))
    rows = tables.get(n.args[0].value.id)
    if not rows or any(r.get(n.args[0].attr) is None for r in rows):
        raise Missing(ast.unparse(n))
    return sum((r[n.args[0].attr] for r in rows), Decimal(0))
