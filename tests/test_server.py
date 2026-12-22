import json
import random

import pytest
from fastapi.testclient import TestClient

from gx.server import create_app
from gx.store import Store
from gx.synth import make, parties_swapped, subtotal_as_total


@pytest.fixture
def api(tmp_path):
    store, replies = Store(str(tmp_path / "t.db")), []
    client = TestClient(create_app(store, lambda messages: replies.pop(0)))
    client.replies, client.store = replies, store
    return client


def send(api, mistake=None):
    text, x = make(random.Random(3))
    if mistake:
        mistake(x, text, random.Random(0))
    api.replies += [json.dumps(x)] * 2
    r = api.post("/extract", json={"text": text}).json()
    api.replies.clear()
    return r


def test_clean_documents_skip_the_queue(api):
    r = send(api)
    assert (r["status"], r["model_calls"]) == ("auto", 1)
    assert api.get("/queue").json() == {"queue": [], "stats": {"auto": 1}}
    assert api.store.get(r["id"])["final"]["values"]["total"] == r["values"]["total"]


def test_review_correct_and_export(api):
    r = send(api, subtotal_as_total)
    assert r["status"] == "review" and api.store.get(r["id"])["final"] is None
    fixed = {"action": "approve", "reviewer": "Sam", "values": {**r["values"], "total": "lots"}, "tables": r["tables"]}
    bad = api.post(f"/docs/{r['id']}/decision", json=fixed)
    assert bad.status_code == 422 and "total" in bad.json()["detail"][0]
    fixed["values"]["total"] = "£1,000.00"
    assert api.post(f"/docs/{r['id']}/decision", json=fixed).status_code == 200
    assert api.post(f"/docs/{r['id']}/decision", json=fixed).status_code == 409
    case, = api.store.labelled()
    assert case["expected"]["values"]["total"] == "1000.00"


def test_reject_and_errors(api):
    r = send(api, subtotal_as_total)
    assert api.post(f"/docs/{r['id']}/decision", json={"action": "reject", "reviewer": "Sam"}).status_code == 200
    assert api.store.labelled() == []
    assert api.get("/docs/99/detail").status_code == 404
    assert api.post("/extract", json={"text": "x", "schema_name": "../secrets"}).status_code == 422
    assert api.post("/extract", json={"text": "x", "schema_name": "nope"}).status_code == 404


def test_swapped_parties_are_a_known_miss(api):
    assert send(api, parties_swapped)["status"] == "auto"
