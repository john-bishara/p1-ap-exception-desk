# Evaluation — AP Exception Desk

These results are a **mechanism demo on synthetic fixtures, not a real-world accuracy claim**.
Raw numbers: [`eval/baseline.json`](eval/baseline.json). Re-run with
`uv run --project api python -m apdesk.eval.run`.

## Results (2026-12-01)

| Check | Result |
|---|---|
| Offline suite (`pytest` + UI unit tests) | all pass (Python tests include the 66 KoSIT files) |
| Official **KoSIT XRechnung business cases (v2026-08-31)**, 33 cases / 66 files | all parse; this desk's own rules raise **zero** errors on them |
| Held-out set (n=6 invoices, written independently from a fixture schema without access to the code) | 6/6 labels, 2/2 failing rule IDs, 2/2 variance lines |
| Recorded AI text, held-out exceptions (n=4) | 4/4 from a model; 4/4 drafts name the invoice; 4/4 name every rule ID / variance line |
| Docker smoke test (`docker compose`, both healthchecks, API through the UI proxy) | pass |

## How to read them

- **Labels are deterministic code.** Validation, PO matching, labels and the EXTF export never use the model,
  so the AI mode does not change the held-out labels.
- **KoSIT.** "Tested against the official KoSIT XRechnung business cases" means only that this desk's 22 rules
  raise no false errors on those valid samples. It says nothing about catching every error. It is **not**
  KoSIT certification and **not** KoSIT validation, and this is **not** a full EN 16931 validator: there is no
  schematron and no KoSIT Java validator.
- **AI text checks are string heuristics**, not a quality score: they check that the text came from a model,
  names the invoice and names every failing rule ID or variance line.
- **n is small.** Six held-out invoices (2 clean, 2 validation errors, 2 PO variances) show the mechanism works
  end to end; they do not estimate accuracy on real supplier invoices.

## AI modes

`APDESK_MODE` selects where explanations and supplier drafts come from.

| Mode | Source of the text | For whom |
|---|---|---|
| `offline` (default) | Recordings in `fixtures/llm_recordings/`. They are real model output, recorded on 2026-12-01 with the Claude Code CLI (`claude-sonnet-5-5`; each file records `model`, `source`, `recorded_at`). Without a recording the desk uses a fixed template, labelled "Textvorlage (nicht KI-generiert)". | demos, tests, CI |
| `live` | Claude API, `claude-sonnet-5-5`, with **the client's own** `ANTHROPIC_API_KEY`. Spend is estimated per call and capped (`APDESK_LIVE_SPEND_CAP_USD`, default USD 5). | client deployments |
| `claude-cli` | The locally installed, logged-in Claude Code CLI, called with `claude -p --output-format json`, no tools, no MCP, with a timeout and a per-call spend cap. Host only (not in Docker; without the CLI the desk falls back to offline). | local testing on the developer's own subscription only |

```bash
APDESK_MODE=live ANTHROPIC_API_KEY=... docker compose up --build   # a client's deployment
APDESK_MODE=claude-cli bash scripts/demo-local.sh                     # developer, local test
uv run --project api python -m apdesk.eval.record                     # re-record offline outputs (claude-cli)
```

- In every mode the prompt is redacted (IBAN, email, phone, contact names) and logged locally **before** the
  call, and supplier text sits inside an escaped data block.
- A failed AI step (refusal, cut-off output, timeout, bad JSON, spend cap) leaves the invoice in the queue
  with "KI-Erklärung ausstehend"; the next ingest retries. A template is never presented as AI output.
- `live` mode is covered by unit tests against a mocked SDK client only; it has not been run against the API.
  The offline recordings were made with `claude-cli` (7 demo + 4 held-out exceptions).
- `claude-cli` uses the developer's personal Claude subscription. It is not a way to run the desk for a client.
