import argparse
import json
import random
import sys


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="gx")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="extract one document (exit 3 if it needs review)")
    r.add_argument("file")
    r.add_argument("--schema", default="invoice", help="built-in name or a .yaml path")
    r.add_argument("--db", help="also save the result to this review database")
    c = sub.add_parser("check", help="check an extraction made elsewhere, with no model call")
    c.add_argument("file")
    c.add_argument("extraction", help="JSON file")
    c.add_argument("--schema", default="invoice")
    b = sub.add_parser("bench", help="plant known mistakes and count how many are caught")
    b.add_argument("-n", type=int, default=1000)
    b.add_argument("--seed", type=int, default=0)
    b.add_argument("--json", action="store_true")
    s = sub.add_parser("serve", help="API and review page")
    s.add_argument("--port", type=int, default=8096)
    s.add_argument("--db", default="gx.db")
    s.add_argument("--demo", action="store_true", help="fill the queue with sample invoices, no model needed")
    e = sub.add_parser("export", help="human-approved documents as JSONL test cases")
    e.add_argument("--db", default="gx.db")
    a = p.parse_args(argv)

    from .extract import LLM, ModelError, extract, read_document
    from .schema import load
    from .verify import verify

    try:
        if a.cmd == "run":
            text = read_document(a.file)
            result, _ = extract(text, load(a.schema), LLM())
            print(json.dumps(result.to_json(), indent=2, ensure_ascii=False))
            if a.db:
                from .store import Store
                Store(a.db).add(a.file, a.schema, text, result.to_json())
            return 3 if result.issues else 0
        if a.cmd == "check":
            with open(a.extraction, encoding="utf-8") as f:
                result = verify(json.load(f), read_document(a.file), load(a.schema))
            for i in result.issues:
                print(f"{i.kind:<10} {i.path}: {i.message}")
            print("NEEDS REVIEW" if result.issues else "OK, every value traced and every rule holds")
            return 3 if result.issues else 0
    except (ModelError, ValueError, OSError) as err:
        print(f"gx: {err}", file=sys.stderr)
        return 2
    if a.cmd == "bench":
        from .synth import bench
        out = bench(a.n, a.seed)
        if a.json:
            print(json.dumps(out, indent=1))
            return 0
        print(f"correct extractions sent to review by mistake: {out['false_alarms']} of {out['documents']}\n")
        print("| Planted mistake | Tried | Caught | By |\n|---|---|---|---|")
        for name, m in out["mistakes"].items():
            by = ", ".join(sorted(m["by"], key=m["by"].get, reverse=True)) or "nothing"
            print(f"| {name} | {m['planted']} | {m['caught'] / m['planted']:.1%} | {by} |")
        return 0

    from .store import Store
    store = Store(a.db)
    if a.cmd == "export":
        for row in store.labelled():
            print(json.dumps(row, ensure_ascii=False))
        return 0
    import uvicorn

    from .server import create_app
    if a.demo:
        from .synth import MISTAKES, make
        rng, schema = random.Random(4), load("invoice")
        for i, plant in enumerate([None, *MISTAKES.values()]):
            text, x = make(rng)
            if plant:
                plant(x, text, rng)
            store.add(f"sample-{i + 1}", "invoice", text, verify(x, text, schema).to_json())
    uvicorn.run(create_app(store, LLM()), port=a.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
