# Ledger

Ledger is a long-horizon accounts-payable and close environment with hidden programmatic graders. An agent works a seeded SQLite set of books through SQL and tool actions, then a grader that the agent cannot import scores the final state.

The original Ledger chat demo is still in this repository. The environment lives in `ledger_env/`. Hidden graders, oracle solutions, and shortcut checks live in `ledger_eval/` and are loaded only after an episode ends.

## What the environment is

Each task is a messy AP or close problem: duplicate bills, short-pays, FX, vendor aliases, accruals, credit memos, discounts, three-way match breaks, misposts, tax errors, unapplied cash, and a bank reconciliation. The agent sees a task prompt and the books. It does not see the grader.

`reset(task_id, seed)` builds a deterministic SQLite database and returns an observation. `step(action)` accepts `list_tables`, `describe_table`, `query`, `execute`, or `submit`. Reward from the environment is 0 until an external grader scores the finished books. A task scores 1.0 only when the end state is exact to the cent, required entries are posted, wrong entries are absent, and source rows were not deleted.

## Tasks

| task_id | What the agent must finish |
| --- | --- |
| `dup_exact` | Void the rescanned copy of an already posted invoice and leave AP unchanged. |
| `dup_near` | Hold a suffixed near-duplicate of a posted invoice without posting it. |
| `partial_short_pay` | Apply a partial payment, leave the unpaid remainder on AP, and ignore another vendor's payment. |
| `fx_invoice_date` | Post a EUR invoice in USD using the invoice-date FX rate. |
| `vendor_alias` | Match `ACME Corporation Ltd` to Acme Corp by tax id and alias, not the lookalike vendor. |
| `accrual_reversal` | Accrue a March receipt whose invoice is dated April, and do not post that invoice in March. |
| `credit_memo` | Apply a vendor credit memo to the related open invoice and leave the other memo open. |
| `early_pay_discount` | Take 2/10 on a payment inside the window and pay a late invoice at gross. |
| `three_way_match` | Hold a PO / receipt / invoice quantity break, accrue received quantity, and post the clean invoice. |
| `misposted_gl` | Reclass a posted invoice from freight to the vendor default GL without reversing AP. |
| `bank_recon` | Book the bank fee, record outstanding check and deposit in transit, and tie adjusted cash. |
| `tax_short_pay` | Post AP at the PO tax rate, not the overbilled tax, and keep a billed-versus-payable workpaper. |
| `unapplied_payment` | Apply a payment with no invoice reference to the open invoice whose balance matches. |

## How grading works

The grader reads the final database. It checks that journals balance, source table row counts did not shrink, required statuses and cent amounts are present, and known shortcuts fail. Tests prove, for every task, that the oracle scores 1.0, a no-op submit scores 0.0, and one plausible shortcut scores 0.0.

The agent package `ledger_env` does not import `ledger_eval`. The runner loads the grader only after `submit` or the step limit.

## Quickstart

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=. python -m pytest -q rl_tests
PYTHONPATH=. python -m ledger_env.runner --agent oracle --seed 7 --out runs/oracle
PYTHONPATH=. python -m ledger_env.runner --agent noop --seed 7 --out runs/noop
```

To score a model, set a LiteLLM provider key and run:

```bash
export OPENROUTER_API_KEY=...
export LEDGER_MODEL=openrouter/openai/gpt-4o-mini
PYTHONPATH=. python -m ledger_env.runner --agent llm --seed 7 --out runs/llm
```

The runner writes per-task JSON trajectories under the output directory and prints a summary table.

Harbor-style task folders can be exported with:

```bash
PYTHONPATH=. python -m ledger_env.harbor_export --out harbor_tasks
```

## Baseline results

Not yet run. No model API key was available when this environment was added, so the table is empty on purpose.

| model | seed | mean score | notes |
| --- | --- | --- | --- |
|  |  |  | not yet run |

## Original Ledger demo

Ledger is also an accounts-payable agent. You talk to it in one chat, attach an invoice, and it records the decision on a SQL ledger grid. Python makes the accounting decision and runs each ledger action. Groq (`qwen/qwen3.8-27b`) reads the PDF and explains what happened.

### What the demo does

- Reads the vendor, invoice number, date, purchase order, goods receipt, and amounts.
- Checks the vendor, purchase order, goods receipt, and tax arithmetic.
- Writes a clean match as `NEEDS_APPROVAL`. A mismatch is `NEEDS_REVIEW` with a code such as `QUANTITY_MISMATCH`.
- Fills the grid one cell at a time, then reads the row back from SQL. The task counts only when that read matches.
- Holds a duplicate, an unknown vendor, a bad scan, or an invoice with missing fields. Those do not get a new row.
- After a verified result, emails it with AgentMail when you give an address, and posts it to Slack. A named `#channel` wins. Otherwise the post goes to `#general`.
- Answers a message with no file: what it can do, what it can access, and the current progress.

It asks only for a detail it cannot invent, such as an email address or which Helios vendor to use. It does not type `APPROVED` or `POSTED`. A person approves a `NEEDS_APPROVAL` row. It does not send payments.

`CONTEXT.md` is the longer note on those rules.

### Demo layout

```
backend/          FastAPI app, ledger rules, and the computer-use worker
frontend/         React chat and ledger grid
mini_hyperbots_invoice_pack/   synthetic invoices for the demo
ledger_env/       RL environment, tools, and runner
ledger_eval/      hidden graders, oracle, and shortcut checks
requirements.txt  Python dependencies
.env.example      keys the server reads
```

SQLite for the demo is created at `backend/data/accounting.db` on first run. That file stays on the machine.

### Run the demo

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set GROQ_API_KEY
cd frontend && npm install && npm run build && cd ..
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Attach `northwind-inv-2001.pdf` and send "Look after this invoice." If that invoice is already on the ledger, the agent holds it instead of writing a second row.

`EXTRACTOR=template` uses a fixed reader so tests do not call a model. `CUA_HEADLESS=0` is the local default.

### Keys

Copy `.env.example` to `.env`. The server needs `GROQ_API_KEY` to read invoices and to talk.

- AgentMail: `AGENTMAIL_API_KEY` and `AGENTMAIL_INBOX_ID`
- Slack: `SLACK_BOT_TOKEN` or `SLACK_ACCESS_TOKEN`, and optionally `SLACK_DEFAULT_CHANNEL`

A missing key is reported in the chat. The service stays disconnected.

### Tests

```bash
PYTHONPATH=backend python -m pytest -q -m "not live"
PYTHONPATH=backend python -m pytest -q -m live
PYTHONPATH=. python -m pytest -q rl_tests
```

Ground-truth decisions live in `backend/tests/ground_truth.py`. The agent package does not import them.

### Limits

- Synthetic invoices only.
- One SQLite file for the demo. No sign-in and no multi-company books.
- A poor scan needs a local Tesseract install and stops for a clearer copy.
- The worker has no shell and no general filesystem tool.
- Model baseline scores for the RL environment are not yet run.
