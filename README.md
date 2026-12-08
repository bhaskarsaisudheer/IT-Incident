# IT Incident Triage

Multi-agent triage for IT incidents. A classifier, a log analyst, and a resolver retrieve evidence from Chroma, and a human has to approve any operational action before it is recorded.

The published accuracy number is from the offline local crew on a fixed benchmark, not from a live model call.

**Resume line:** Built specialized agents for incident classification, log analysis, and resolution suggestion, using tool calling to query logs and runbooks. Processed unstructured logs and PDF runbooks into embeddings with ChromaDB for RAG-based root-cause retrieval. Added guardrails (tool allow-lists, human approval) and evaluated triage accuracy on 30 held-out incidents (100%; ticket-only baseline 66.7%).

## What the 100% measures

`python -m app.eval` scores 30 labeled incidents that are never written into the index.

| Set | Count | What it checks |
| --- | ---: | --- |
| Clear tickets | 20 | The ticket itself uses the correct runbook's language. |
| Misleading tickets | 10 | The ticket uses another failure's language. The attached logs carry the real fault. |

| Metric | Result |
| --- | ---: |
| Triage accuracy (runbook + category + severity) | 100% |
| Root-cause runbook | 100% |
| Ticket-only classifier | 66.7% (20/30) |
| Misleading tickets corrected by log analysis | 10/10 |

Severity follows an impact rubric (`all customers`, `many customers`, `subset of customers`, `one user`, plus attack language). Non-production incidents are capped at medium unless the text describes an attack or data loss. This is a synthetic benchmark with distinctive log lines, not a sample of production tickets.

## Architecture

```text
ticket + logs
    -> classifier        search_runbooks, search_similar_incidents
    -> log analyst       search_logs
    -> resolver          search_runbooks, get_runbook
    -> approval gate     restart / scale / failover / rotate / expand / dns / edge control
```

Runbooks are rendered to PDF, extracted with pypdf, and indexed. Sample logs are written under `data/logs` and chunked with LangChain's text splitter. The default vectors are TF-IDF embeddings stored in Chroma, so the index and the eval run offline. Set `EMBEDDING_PROVIDER=openai` to use OpenAI embeddings instead.

`TRIAGE_ENGINE=auto` uses the LangChain tool-calling crew when `OPENAI_API_KEY` is set, and the local crew otherwise. `engine=crewai` runs the same allow-listed tools through CrewAI when that package is installed.

Agents cannot call operational tools. Those tools run only after `POST /api/incidents/{id}/approval`, and even then they are simulated: the result is an audit record, not a change to live infrastructure. If `APPROVAL_TOKEN` is set, the approval request must send `X-Approval-Token`.

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m scripts.seed
python -m app.eval
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. The misleading sample is the disk-full incident that looks like a gateway 504. Approving it records an `expand_disk` simulation.

```bash
pytest
docker compose up --build
```

CrewAI is optional:

```bash
pip install crewai
```

Then send `"engine": "crewai"` with `OPENAI_API_KEY` set.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/triage` | Run the crew |
| `POST` | `/api/incidents/{id}/approval` | Approve or reject. Body: `decision`, `approver`, `note` |
| `GET` | `/api/guardrails/self-check` | Show blocked cross-agent tool calls |
| `POST` | `/api/runbooks` | Upload another PDF runbook (`file`, `title`, `category`, `runbook_id`) |
| `POST` | `/api/eval/run` | Recompute the benchmark |
| `POST` | `/api/index/rebuild` | Regenerate PDFs, logs, and the Chroma index |
| `GET` | `/health` | Engine and collection counts |
