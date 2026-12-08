import json
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import ROOT
from app.errors import AppError, LlmUnavailable
from app.eval.cases import CASES
from app.eval.evaluate import evaluate, results_path
from app.guardrails.approval import decide
from app.knowledge.catalog import RUNBOOKS
from app.rag.ingest import ensure_index, rebuild_index, save_upload
from app.rag import store
from app.schemas import ApprovalIn, IncidentIn
from app.services.incidents import get_incident, list_incidents
from app.agents.orchestrator import resolve_engine, triage
from app.tools.registry import ALLOW, self_check

_RUNBOOK_ID = re.compile(r"^RB-[A-Z0-9-]{2,32}$")
_CATEGORY = re.compile(r"^[a-z][a-z0-9_-]{1,32}$")


def create_app() -> FastAPI:
    app = FastAPI(
        title="IT Incident Triage",
        version=__version__,
        summary="Multi-agent classification, log analysis, and resolution with retrieval and human approval.",
    )

    @app.exception_handler(AppError)
    async def app_error(_request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.get("/health")
    def health():
        ensure_index()
        return {
            "status": "ok",
            "version": __version__,
            "engine": resolve_engine(None),
            "runbooks": store.count(store.RUNBOOKS),
            "log_chunks": store.count(store.LOGS),
            "history": store.count(store.HISTORY),
        }

    @app.post("/api/triage")
    def triage_incident(incident: IncidentIn):
        try:
            return triage(incident)
        except LlmUnavailable:
            raise
        except AppError:
            raise

    @app.get("/api/incidents")
    def incidents():
        items = list_incidents()
        items.sort(key=lambda item: item.get("created_at", ""), reverse=True)
        return {"incidents": items[:30]}

    @app.get("/api/incidents/{incident_id}")
    def incident_detail(incident_id: str):
        found = get_incident(incident_id)
        if not found:
            return JSONResponse(status_code=404, content={"detail": "Incident not found."})
        return found

    @app.post("/api/incidents/{incident_id}/approval")
    def approve(
        incident_id: str,
        body: ApprovalIn,
        x_approval_token: str | None = Header(default=None),
    ):
        return decide(incident_id, body.decision, body.approver, body.note, x_approval_token)

    @app.post("/api/index/rebuild")
    def rebuild():
        return rebuild_index()

    @app.get("/api/runbooks")
    def runbooks():
        ensure_index()
        records = list(store.load_records().values())
        return {
            "runbooks": [
                {
                    "runbook_id": item["runbook_id"],
                    "title": item["title"],
                    "category": item["category"],
                    "source_pdf": item.get("source_pdf", ""),
                }
                for item in records
            ]
        }

    @app.post("/api/runbooks")
    async def upload_runbook(
        file: UploadFile = File(...),
        title: str = Form(...),
        category: str = Form(...),
        runbook_id: str = Form(...),
    ):
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            return JSONResponse(status_code=400, content={"detail": "Upload a PDF runbook."})
        if not _RUNBOOK_ID.match(runbook_id):
            return JSONResponse(status_code=400, content={"detail": "Runbook id must look like RB-APP-100."})
        if not _CATEGORY.match(category):
            return JSONResponse(status_code=400, content={"detail": "Category must be a short lowercase slug."})
        payload = await file.read()
        if not payload or len(payload) > 5_000_000:
            return JSONResponse(status_code=400, content={"detail": "PDF must be between 1 byte and 5 MB."})
        try:
            stats = save_upload(runbook_id, title.strip(), category.strip(), Path(file.filename).name, payload)
        except ValueError as exc:
            return JSONResponse(status_code=409, content={"detail": str(exc)})
        return stats

    @app.get("/api/guardrails/self-check")
    def guardrails():
        return {"checks": self_check(), "allow": {name: sorted(tools) for name, tools in ALLOW.items()}}

    @app.get("/api/examples")
    def examples():
        demos = []
        for case in CASES:
            if not case.get("demo"):
                continue
            demos.append(
                {
                    "id": case["id"],
                    "title": case["title"],
                    "description": case["description"],
                    "service": case["service"],
                    "environment": case["environment"],
                    "logs": case["logs"],
                    "difficulty": case["difficulty"],
                    "expected_runbook_id": case["expected_runbook_id"],
                    "expected_category": case["expected_category"],
                    "expected_severity": case["expected_severity"],
                }
            )
        return {"examples": demos, "builtin_runbooks": len(RUNBOOKS)}

    @app.get("/api/eval/latest")
    def latest_eval():
        path = results_path()
        if not path.exists():
            return JSONResponse(status_code=404, content={"detail": "No evaluation has been run yet."})
        return json.loads(path.read_text())

    @app.post("/api/eval/run")
    def run_eval():
        summary = evaluate()
        summary.pop("results_path", None)
        return summary

    static = ROOT / "static"
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/")
    def index():
        return FileResponse(static / "index.html")

    return app


app = create_app()
