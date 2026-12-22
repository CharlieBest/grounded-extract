"""Extraction API and review page. No login: it listens on localhost, so put your own auth in front."""

from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .extract import ModelError, extract
from .schema import load, parse
from .store import Store


class ExtractIn(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    schema_name: str = Field("invoice", pattern=r"^\w+$")
    name: str = Field("document", max_length=200)


class Decision(BaseModel):
    action: Literal["approve", "reject"]
    reviewer: str = Field(min_length=1, max_length=100)
    values: dict[str, str | None] = {}
    tables: dict[str, list[dict[str, str | None]]] = {}


def create_app(store: Store, llm) -> FastAPI:
    app = FastAPI(title="grounded-extract")

    def get_schema(name):
        try:
            return load(name)
        except ValueError as e:
            raise HTTPException(404, str(e)) from None

    @app.post("/extract")
    def post_extract(req: ExtractIn):
        schema = get_schema(req.schema_name)
        try:
            result, calls = extract(req.text, schema, llm)
        except ModelError as e:
            raise HTTPException(502, str(e)) from None
        out = result.to_json()
        return {"id": store.add(req.name, req.schema_name, req.text, out), "model_calls": calls, **out}

    @app.get("/queue")
    def queue():
        return {"queue": store.queue(), "stats": store.stats()}

    @app.get("/docs/{doc_id}/detail")
    def detail(doc_id: int):
        if not (doc := store.get(doc_id)):
            raise HTTPException(404, "no such document")
        return doc

    @app.post("/docs/{doc_id}/decision")
    def decide(doc_id: int, d: Decision):
        if not (doc := store.get(doc_id)):
            raise HTTPException(404, "no such document")
        final = None
        if d.action == "approve":
            # People make typos too: a correction must at least be the right type.
            schema = get_schema(doc["schema"])
            errors = []

            def check(path, f, v):
                try:
                    if v not in (None, ""):
                        return str(parse(v, f))
                    if f.required:
                        errors.append(f"{path}: required")
                except ValueError as e:
                    errors.append(f"{path}: {e}")
                return None

            final = {"values": {n: check(n, f, d.values.get(n)) for n, f in schema.fields.items()},
                     "tables": {t.name: [{c: check(f"{t.name}[{i}].{c}", f, r.get(c)) for c, f in t.columns.items()}
                                         for i, r in enumerate(d.tables.get(t.name, []))]
                                for t in schema.tables.values()}}
            if errors:
                raise HTTPException(422, errors)
        if not store.decide(doc_id, "approved" if d.action == "approve" else "rejected", final, d.reviewer):
            raise HTTPException(409, "already reviewed")
        return {"ok": True}

    @app.get("/", response_class=HTMLResponse)
    def page():
        return (Path(__file__).parent / "review.html").read_text(encoding="utf-8")

    return app
