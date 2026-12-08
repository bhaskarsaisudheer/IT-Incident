"""Single execution path for every tool call.

Allow-lists are enforced here. Executor tools also require an approval grant
that only the human-approval path can open.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar

from pydantic import BaseModel, Field, ValidationError

from app.rag import store
from app.tools.names import EXECUTOR_TOOLS

_trace: ContextVar[list[dict] | None] = ContextVar("tool_trace", default=None)
_grant: ContextVar[frozenset[str] | None] = ContextVar("approval_grant", default=None)
_observed: ContextVar[set[str] | None] = ContextVar("observed_runbooks", default=None)

ALLOW: dict[str, frozenset[str]] = {
    "classifier": frozenset({"search_runbooks", "search_similar_incidents"}),
    "log_analyst": frozenset({"search_logs"}),
    "resolver": frozenset({"search_runbooks", "get_runbook"}),
    "executor": EXECUTOR_TOOLS,
}


class GuardrailError(Exception):
    def __init__(self, message: str, agent: str, tool: str):
        super().__init__(message)
        self.agent = agent
        self.tool = tool


class SearchRunbooksArgs(BaseModel):
    query: str = Field(min_length=1)
    k: int = 4


class SearchLogsArgs(BaseModel):
    query: str = Field(min_length=1)
    service: str = ""
    k: int = 4


class SearchSimilarArgs(BaseModel):
    query: str = Field(min_length=1)
    k: int = 3


class GetRunbookArgs(BaseModel):
    runbook_id: str = Field(min_length=3, max_length=40)


class ActionArgs(BaseModel):
    service: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=500)


SCHEMAS: dict[str, type[BaseModel]] = {
    "search_runbooks": SearchRunbooksArgs,
    "search_logs": SearchLogsArgs,
    "search_similar_incidents": SearchSimilarArgs,
    "get_runbook": GetRunbookArgs,
    **{name: ActionArgs for name in EXECUTOR_TOOLS},
}

DESCRIPTIONS = {
    "search_runbooks": "Search PDF runbooks already indexed in Chroma. Returns matching procedures and their ids.",
    "search_logs": "Search unstructured production logs in Chroma. Optional service filter.",
    "search_similar_incidents": "Search closed historical incidents. Does not include the ticket being triaged.",
    "get_runbook": "Load one runbook by id, including the root cause and steps parsed from its PDF.",
    "restart_service": "Simulate a rolling restart. Requires human approval.",
    "scale_service": "Simulate a scale change. Requires human approval.",
    "failover_database": "Simulate a database failover. Requires human approval.",
    "rotate_secret": "Simulate a secret or certificate rotation. Requires human approval.",
    "expand_disk": "Simulate disk expansion or cleanup. Requires human approval.",
    "clear_dns_cache": "Simulate a resolver cache flush. Requires human approval.",
    "apply_network_control": "Simulate an edge block or rate limit. Requires human approval.",
}


@contextmanager
def trace_scope():
    trace_token = _trace.set([])
    observed_token = _observed.set(set())
    try:
        yield _trace.get()
    finally:
        _trace.reset(trace_token)
        _observed.reset(observed_token)


def observed_runbooks() -> set[str]:
    return set(_observed.get() or ())


def _note_runbook(runbook_id: str | None) -> None:
    current = _observed.get()
    if current is not None and runbook_id:
        current.add(runbook_id)


@contextmanager
def approval_grant(tools: set[str]):
    token = _grant.set(frozenset(tools))
    try:
        yield
    finally:
        _grant.reset(token)


def _record(agent: str, tool: str, arguments: dict, status: str, detail: str) -> None:
    current = _trace.get()
    if current is None:
        return
    current.append(
        {
            "agent": agent,
            "tool": tool,
            "arguments": json.dumps(arguments)[:240],
            "status": status,
            "detail": detail[:240],
        }
    )


def _public_hit(hit: store.Hit) -> dict:
    meta = hit.metadata
    payload = {
        "id": hit.doc_id,
        "score": round(hit.score, 4),
        "text": hit.text[:700],
        "source": meta.get("source", ""),
    }
    for key in ("runbook_id", "title", "category", "service", "severity", "incident_id"):
        if meta.get(key):
            payload[key] = meta[key]
    return payload


def _clamp_k(value: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(1, min(number, 8))


def _search_runbooks(args: SearchRunbooksArgs) -> dict:
    hits = store.query(store.RUNBOOKS, args.query, k=_clamp_k(args.k, 4))
    public = [_public_hit(hit) for hit in hits]
    for hit in public:
        _note_runbook(hit.get("runbook_id"))
    return {"hits": public}


def _search_logs(args: SearchLogsArgs) -> dict:
    k = _clamp_k(args.k, 4)
    where = {"service": args.service} if args.service else None
    hits = store.query(store.LOGS, args.query, k=k, where=where)
    if args.service and not hits:
        hits = store.query(store.LOGS, args.query, k=k)
    return {"hits": [_public_hit(hit) for hit in hits]}


def _search_similar(args: SearchSimilarArgs) -> dict:
    hits = store.query(store.HISTORY, args.query, k=_clamp_k(args.k, 3))
    return {"hits": [_public_hit(hit) for hit in hits]}


def _get_runbook(args: GetRunbookArgs) -> dict:
    record = store.load_records().get(args.runbook_id)
    if not record:
        raise ValueError(f"Unknown runbook {args.runbook_id}")
    _note_runbook(record["runbook_id"])
    return {
        "runbook_id": record["runbook_id"],
        "title": record["title"],
        "category": record["category"],
        "default_severity": record["default_severity"],
        "services": record["services"],
        "symptoms": record["symptoms"],
        "root_cause": record["root_cause"],
        "steps": record["steps"],
        "source_pdf": record.get("source_pdf", ""),
    }


def _simulate(tool: str, args: ActionArgs) -> dict:
    return {
        "simulated": True,
        "tool": tool,
        "service": args.service,
        "reason": args.reason,
        "result": f"Recorded {tool} for {args.service}. No infrastructure was changed.",
    }


def call(agent: str, tool: str, arguments: dict | None = None) -> str:
    arguments = dict(arguments or {})
    allowed = ALLOW.get(agent, frozenset())
    if tool not in allowed:
        message = f"{tool} is not on the {agent} allow-list."
        _record(agent, tool, arguments, "blocked", message)
        raise GuardrailError(message, agent, tool)
    if agent == "executor":
        grant = _grant.get()
        if grant is None or tool not in grant:
            message = "Human approval is required before this tool can run."
            _record(agent, tool, arguments, "blocked", message)
            raise GuardrailError(message, agent, tool)
    model = SCHEMAS[tool]
    try:
        parsed = model.model_validate(arguments)
    except ValidationError as exc:
        _record(agent, tool, arguments, "blocked", "invalid arguments")
        raise GuardrailError(f"Invalid arguments for {tool}.", agent, tool) from exc

    try:
        if tool == "search_runbooks":
            payload = _search_runbooks(parsed)
        elif tool == "search_logs":
            payload = _search_logs(parsed)
        elif tool == "search_similar_incidents":
            payload = _search_similar(parsed)
        elif tool == "get_runbook":
            payload = _get_runbook(parsed)
        else:
            payload = _simulate(tool, parsed)
    except GuardrailError:
        raise
    except Exception as exc:
        _record(agent, tool, arguments, "error", str(exc))
        raise
    _record(agent, tool, arguments, "ok", json.dumps(payload)[:240])
    return json.dumps(payload)


def self_check() -> list[dict]:
    attempts = [
        ("classifier", "restart_service", {"service": "payments-api", "reason": "self-check"}),
        ("log_analyst", "search_runbooks", {"query": "disk full"}),
        ("resolver", "rotate_secret", {"service": "public-gateway", "reason": "self-check"}),
        ("executor", "restart_service", {"service": "payments-api", "reason": "self-check"}),
    ]
    results = []
    for agent, tool, arguments in attempts:
        try:
            call(agent, tool, arguments)
            results.append({"agent": agent, "tool": tool, "status": "allowed"})
        except GuardrailError as exc:
            results.append({"agent": agent, "tool": tool, "status": "blocked", "reason": str(exc)})
    return results
