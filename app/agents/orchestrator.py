from datetime import datetime, timezone
from uuid import uuid4

from app.agents.crewai_crew import run_crewai
from app.agents.langchain_crew import run_langchain
from app.agents.local import run_local
from app.config import get_settings
from app.errors import AppError
from app.rag.ingest import ensure_index
from app.schemas import IncidentIn
from app.services.incidents import save_incident
from app.tools.registry import trace_scope

_ENGINES = {"auto", "local", "langchain", "crewai"}


def resolve_engine(requested: str | None) -> str:
    choice = (requested or get_settings().triage_engine or "auto").strip().lower()
    if choice not in _ENGINES:
        raise AppError(f"Unknown engine '{choice}'. Use auto, local, langchain, or crewai.")
    if choice == "auto":
        return "langchain" if get_settings().openai_api_key else "local"
    return choice


def _package(incident: IncidentIn, findings: dict, tool_trace: list[dict]) -> dict:
    steps = findings.get("steps") or []
    status = "awaiting_approval" if any(step.get("requires_approval") for step in steps) else "ready"
    return {
        "id": "INC-" + uuid4().hex[:8].upper(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "title": incident.title,
        "description": incident.description,
        "service": incident.service,
        "environment": incident.environment,
        "logs": incident.logs,
        "engine": findings.get("engine", "local"),
        "notes": findings.get("notes") or [],
        "classifier_category": findings.get("classifier_category", "unknown"),
        "classifier_runbook_id": findings.get("classifier_runbook_id", ""),
        "classifier_confidence": findings.get("classifier_confidence", 0),
        "classifier_rationale": findings.get("classifier_rationale", ""),
        "category": findings.get("category", "unknown"),
        "severity": findings.get("severity", "medium"),
        "severity_rationale": findings.get("severity_rationale", ""),
        "confidence": findings.get("confidence", 0),
        "runbook_id": findings.get("runbook_id", ""),
        "runbook_title": findings.get("runbook_title", ""),
        "runbook_typical_severity": findings.get("runbook_typical_severity", ""),
        "root_cause": findings.get("root_cause", ""),
        "ranked_runbooks": findings.get("ranked_runbooks") or [],
        "log_summary": findings.get("log_summary", ""),
        "signatures": findings.get("signatures") or [],
        "evidence": findings.get("evidence") or [],
        "steps": steps,
        "status": status,
        "approval": None,
        "execution_log": [],
        "tool_trace": tool_trace,
    }


def triage(incident: IncidentIn, engine: str | None = None, persist: bool = True) -> dict:
    ensure_index()
    selected = resolve_engine(engine if engine is not None else incident.engine)
    with trace_scope() as trace:
        if selected == "local":
            findings = run_local(incident)
        elif selected == "langchain":
            findings = run_langchain(incident)
        else:
            findings = run_crewai(incident)
        tool_trace = [dict(item) for item in trace]
    report = _package(incident, findings, tool_trace)
    if persist:
        save_incident(report)
    return report
