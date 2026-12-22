# grounded-extract

**Turns documents into JSON you can act on.** A model reads the document; plain code then checks every value against the page. Anything that can't be traced or doesn't add up goes to a person, with the reason shown.

![Review page: the total was misread, and both failed checks are listed beside the document](docs/review.png)

## Why
Getting JSON out of an invoice is the easy part. The hard part is knowing which 1 in 50 is wrong before it's paid. Asking the model "are you sure?" doesn't help much, because it's the same model. This project never asks: the checks are ordinary code.

## How it works
```
document ─► model ─► value + the exact text it came from ─► checks ─► all pass ─► auto
              ▲                                                │
              └────────── one retry, told what failed ◄────────┤
                                                               └─► still failing ─► review queue ─► approved
                                                                                                       │
                                               test cases for the next prompt or model change ◄────────┘
```
| Check | Question it answers |
|---|---|
| **grounding** | Is the quoted text really on the page, and does the value follow from it? `£4,395.96` doesn't support `4359.96` |
| **rule** | Do the sums work? Lines add up to the subtotal, subtotal + VAT = total, due date isn't before issue date |
| **missing** | Is something required absent, or left out although its label is on the page? |
| **type** | Is it a real date, number or piece of text? |

## Does it catch mistakes?
`gx bench` takes 1,000 generated invoices with known answers, plants one realistic mistake at a time, and counts how many are noticed:

| Planted mistake | Tried | Caught | By |
|---|---|---|---|
| Digits swapped in the total | 1000 | 100% | grounding, rule |
| Invoice number misread, quote misread too | 1000 | 100% | grounding |
| Subtotal returned as total | 1000 | 100% | rule |
| Day and month swapped | 344 | 100% | grounding, rule |
| Line item dropped | 1000 | 100% | rule |
| Line item repeated | 1000 | 100% | grounding, rule |
| PO number on the page but skipped | 596 | 100% | missing |
| PO number invented | 404 | 100% | grounding |
| Line misread, totals adjusted to fit | 1000 | 100% | grounding |
| Issue and due dates swapped | 621 | 100% | rule |
| Account number returned as PO number | 404 | 100% | grounding |
| **Supplier and customer swapped** | 1000 | **0%** | nothing |

None of the 1,000 correct extractions were sent to review.

**How to read this.** It tests the checker, not a model, and the invoices are clean generated text, so the 100% rows show the logic is right rather than predict results on your scans. The last row is a real blind spot: both names are on the page and no sum depends on them. The fix is to match suppliers against a list of ones you already know. An earlier version also missed the account-number case, which is why fields can now be marked `labelled`.

## Run
```bash
pip install -e ".[dev]"

gx serve --demo                                     # review page with sample data, no model: localhost:8096
gx check examples/invoice.pdf examples/invoice.json # check an existing extraction, no model
gx bench                                            # the table above

export LLM_BASE_URL=http://localhost:8080/v1        # llm-router, OpenAI, DeepSeek, Ollama...
export LLM_API_KEY=... LLM_MODEL=auto
gx run invoice.pdf                                  # exit 0 = passed, 3 = needs review
gx export > cases.jsonl                             # human-approved documents as test cases
```
| API | |
|---|---|
| `POST /extract` | `{"text": "...", "schema_name": "invoice"}` → values, sources, issues, `status: auto or review` |
| `GET /queue`, `GET /docs/{id}/detail` | what's waiting, and why |
| `POST /docs/{id}/decision` | approve with corrections, or reject. Corrections are type-checked too, and two people can't review the same document twice |

## Adding a document type
A YAML file, no code. See [`delivery_note.yaml`](gx/schemas/delivery_note.yaml):
```yaml
fields:
  total_cases: { type: number, required: true }
tables:
  items:
    columns:
      cases: { type: number, required: true }
rules:
  - { check: "sum(items.cases) == total_cases" }
```
Rules support `+ - * /`, one comparison and `sum(table.column)`. They're parsed, never executed, so a schema file can't run code. A rule naming a field that doesn't exist fails when the schema loads.

## Design decisions
- **No confidence scores.** A model's own confidence isn't a probability. "The total doesn't match its source" is something a reviewer can act on; "87%" isn't.
- **The retry can't cheat.** The model is told what failed and told not to adjust numbers to fit. If it does anyway, grounding catches it, because the new number isn't on the page. A retry that makes things worse is thrown away.
- **Dates are read twice**, once by the model and once by code using the schema's day/month order.
- **The document is untrusted.** The prompt says to ignore instructions inside it, and invented values would still have to appear on the page. Text already on the page can still mislead it, so don't let `auto` alone release a payment.

## Limitations
- Needs a text layer. Scanned PDFs have to go through OCR first, and `gx` says so instead of returning nothing.
- Not yet measured with a live model on real documents. That's the next step: run it over a labelled set and report how much passes automatically and how much of that is right.
- The server has no login. It listens on localhost only; put your own authentication in front.
- Invoices in one currency with one VAT total. Discounts and mixed VAT need extra fields and rules.

## Works with
`llm-router` · `pii-shield` · `llm-eval-harness` · `lora-triage`

All company names and invoices are made up. MIT licence.
