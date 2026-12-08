"""LangChain tool-calling crew.

The model may retrieve and explain. It cannot run operational tools, and a
runbook id is accepted only when a tool result actually returned it. Severity
still comes from the impact rubric, and steps still come from the parsed PDF.
"""

from __future__ import annotations

import json
import re

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_openai import ChatOpenAI

from app.agents.local import run_local, ticket_text
from app.agents.severity import assess_severity
from app.agents.signals import select_signatures
from app.config import get_settings
from app.errors import LlmUnavailable
from app.schemas import IncidentIn
from app.tools import registry
from app.tools.registry import DESCRIPTIONS, SCHEMAS


def _message_text(message) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                parts.append(str(block.get("text") or block.get("content") or ""))
        return "\n".join(part for part in parts if part)
    return str(content or "")


def _extract_json(text: str) -> dict | None:
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    raw = fenced.group(1) if fenced else text
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _tools_for(agent: str) -> list[StructuredTool]:
    tools = []
    for name in sorted(registry.ALLOW[agent]):

        def _run(_agent=agent, _name=name, **kwargs):
            return registry.call(_agent, _name, kwargs)

        tools.append(
            StructuredTool.from_function(
                func=_run,
                name=name,
                description=DESCRIPTIONS[name],
                args_schema=SCHEMAS[name],
                infer_schema=False,
            )
        )
    return tools


def _turn(llm: ChatOpenAI, agent: str, system: str, user: str) -> dict | None:
    model = llm.bind_tools(_tools_for(agent))
    messages = [SystemMessage(content=system), HumanMessage(content=user)]
    try:
        for _ in range(4):
            ai = model.invoke(messages)
            messages.append(ai)
            calls = getattr(ai, "tool_calls", None) or []
            if not calls:
                return _extract_json(_message_text(ai))
            for call in calls:
                name = call.get("name", "")
                args = call.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {"query": args}
                try:
                    result = registry.call(agent, name, args)
                except registry.GuardrailError as exc:
                    result = json.dumps({"blocked": True, "reason": str(exc)})
                messages.append(ToolMessage(content=result, tool_call_id=call.get("id") or name))
        return _extract_json(_message_text(messages[-1]))
    except registry.GuardrailError:
        raise
    except Exception as exc:
        raise LlmUnavailable(f"LangChain agent '{agent}' failed: {exc}") from exc


def _from_record(incident: IncidentIn, record: dict, classifier: dict, analyst: dict, notes: list[str]) -> dict:
    signatures = select_signatures(incident.logs)
    severity, rationale = assess_severity(
        "\n".join([incident.title, incident.description, incident.logs]),
        incident.environment,
    )
    typical = record.get("default_severity", "")
    if typical:
        rationale = f"{rationale} The matched runbook's typical severity is {typical}."
    summary = (analyst or {}).get("summary") or (
        "High-signal lines: " + " | ".join(signatures[:3]) if signatures else "No high-signal log line was attached."
    )
    return {
        "engine": "langchain",
        "notes": notes + [f"Model: {get_settings().openai_model}. Severity and approval steps are policy, not model output."],
        "classifier_category": record.get("category", "unknown") if classifier.get("runbook_id") == record.get("runbook_id") else classifier.get("category", "unknown"),
        "classifier_runbook_id": classifier.get("runbook_id", ""),
        "classifier_confidence": 0.8,
        "classifier_rationale": classifier.get("rationale") or "Classifier choice was copied from a tool result.",
        "category": record.get("category", "unknown"),
        "severity": severity,
        "severity_rationale": rationale,
        "confidence": 0.8,
        "runbook_id": record.get("runbook_id", ""),
        "runbook_title": record.get("title", ""),
        "runbook_typical_severity": typical,
        "root_cause": record.get("root_cause", ""),
        "ranked_runbooks": [
            {
                "runbook_id": record.get("runbook_id", ""),
                "title": record.get("title", ""),
                "category": record.get("category", ""),
                "score": 0.8,
            }
        ],
        "log_summary": summary,
        "signatures": signatures,
        "evidence": analyst.get("evidence") if isinstance(analyst.get("evidence"), list) else [],
        "steps": record.get("steps", []),
    }


def run_langchain(incident: IncidentIn) -> dict:
    settings = get_settings()
    if not settings.openai_api_key:
        raise LlmUnavailable("LangChain engine requires OPENAI_API_KEY.")
    llm = ChatOpenAI(model=settings.openai_model, temperature=0, api_key=settings.openai_api_key)
    ticket = ticket_text(incident)
    classifier = _turn(
        llm,
        "classifier",
        "You are the incident classifier. Use only your retrieval tools. "
        "Do not propose restarts, failovers, or other changes. "
        'After the tools return, reply with JSON only: {"runbook_id": "", "category": "", "rationale": ""}. '
        "Copy runbook_id from a tool result.",
        ticket,
    ) or {}
    analyst = _turn(
        llm,
        "log_analyst",
        "You are the log analyst. Call search_logs before answering. "
        'Reply with JSON only: {"summary": "", "evidence": []}.',
        f"{ticket}\n\nAttached logs:\n{incident.logs or '(none)'}",
    ) or {}
    resolver = _turn(
        llm,
        "resolver",
        "You are the resolver. Search runbooks, then get_runbook for the best id. "
        "Prefer distinctive error lines over the ticket's guess. "
        "Do not claim a tool ran unless it is in the runbook steps. "
        'Reply with JSON only: {"runbook_id": "", "rationale": ""}.',
        f"{ticket}\n\nLog lines:\n{incident.logs or '(none)'}",
    ) or {}

    seen = registry.observed_runbooks()
    notes: list[str] = []
    classifier_id = classifier.get("runbook_id")
    final_id = resolver.get("runbook_id")
    if classifier_id not in seen:
        notes.append("Classifier output was not grounded in a retrieved runbook.")
        classifier_id = None
    if final_id not in seen:
        notes.append("Resolver output was not grounded in a retrieved runbook.")
        final_id = None
    if not final_id or not classifier_id:
        local = run_local(incident)
        local["engine"] = "langchain"
        local["notes"] = notes + ["Local crew filled in the decision the model did not ground in tool output."]
        if final_id:
            local_record = json.loads(registry.call("resolver", "get_runbook", {"runbook_id": final_id}))
            grounded = _from_record(incident, local_record, {**classifier, "runbook_id": classifier_id or local["classifier_runbook_id"]}, analyst, notes)
            grounded["classifier_runbook_id"] = classifier_id or local["classifier_runbook_id"]
            grounded["classifier_category"] = local["classifier_category"] if not classifier_id else grounded["category"]
            if not classifier_id:
                grounded["classifier_runbook_id"] = local["classifier_runbook_id"]
                grounded["classifier_category"] = local["classifier_category"]
                grounded["classifier_rationale"] = local["classifier_rationale"]
            return grounded
        return local

    if final_id not in seen:
        raise LlmUnavailable("Resolver did not retrieve a runbook.")
    record = json.loads(registry.call("resolver", "get_runbook", {"runbook_id": final_id}))
    classifier = {**classifier, "runbook_id": classifier_id}
    return _from_record(incident, record, classifier, analyst, notes)
