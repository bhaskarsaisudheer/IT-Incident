"""Deterministic tool-calling crew.

Each agent can call only the tools on its allow-list. The resolver trusts log
signatures over the ticket text, which is what corrects a misleading ticket.
"""

from __future__ import annotations

import json

from app.agents.ranking import reciprocal_rank_fusion
from app.agents.severity import assess_severity
from app.agents.signals import select_signatures
from app.schemas import IncidentIn
from app.tools import registry


def ticket_text(incident: IncidentIn) -> str:
    return "\n".join(
        [
            incident.title.strip(),
            incident.description.strip(),
            f"service {incident.service.strip()}",
            f"environment {incident.environment.strip()}",
        ]
    )


def _loads(raw: str) -> dict:
    return json.loads(raw)


def _confidence(scores: dict[str, float], winner: str) -> float:
    ordered = sorted(scores.values(), reverse=True)
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return 0.66
    total = ordered[0] + ordered[1]
    if total <= 0:
        return 0.0
    return round(ordered[0] / total, 3)


def run_local(incident: IncidentIn) -> dict:
    ticket = ticket_text(incident)
    runbook_hits = _loads(registry.call("classifier", "search_runbooks", {"query": ticket, "k": 4}))["hits"]
    similar_hits = _loads(
        registry.call("classifier", "search_similar_incidents", {"query": ticket, "k": 3})
    )["hits"]
    if not runbook_hits:
        classifier_runbook = ""
        classifier_category = "unknown"
        classifier_confidence = 0.0
        classifier_rationale = "No runbook was retrieved for this ticket."
    else:
        top = runbook_hits[0]
        classifier_runbook = top.get("runbook_id", "")
        classifier_category = top.get("category", "unknown")
        classifier_confidence = top.get("score", 0.0)
        similar = ", ".join(
            f"{hit.get('incident_id', hit.get('id'))} ({hit.get('category', 'unknown')})"
            for hit in similar_hits[:3]
        ) or "none"
        classifier_rationale = (
            f"Ticket-only retrieval ranked {top.get('title', classifier_runbook)} first "
            f"at score {classifier_confidence:.2f}. Similar closed incidents: {similar}."
        )

    signatures = select_signatures(incident.logs)
    log_query = "\n".join(signatures) if signatures else ticket
    log_hits = _loads(
        registry.call(
            "log_analyst",
            "search_logs",
            {"query": log_query, "service": incident.service, "k": 4},
        )
    )["hits"]
    evidence = []
    for hit in log_hits[:3]:
        source = hit.get("source") or "log"
        evidence.append(f"{source}: {hit.get('text', '')[:320]}")
    if signatures:
        log_summary = "High-signal lines: " + " | ".join(signatures[:3])
    elif incident.logs.strip():
        log_summary = "The attached log did not contain a high-signal error line. Archive search used the ticket text."
    else:
        log_summary = "No log was attached. Archive search used the ticket text."

    rankings: list[tuple[float, list[str]]] = []
    titles: dict[str, dict] = {}
    for line in signatures:
        hits = _loads(registry.call("resolver", "search_runbooks", {"query": line, "k": 3}))["hits"]
        for hit in hits:
            if hit.get("runbook_id"):
                titles[hit["runbook_id"]] = hit
        rankings.append((3.0, [hit.get("runbook_id", "") for hit in hits]))
    ticket_hits = _loads(registry.call("resolver", "search_runbooks", {"query": ticket, "k": 4}))["hits"]
    for hit in ticket_hits:
        if hit.get("runbook_id"):
            titles[hit["runbook_id"]] = hit
    rankings.append((1.0, [hit.get("runbook_id", "") for hit in ticket_hits]))
    scores = reciprocal_rank_fusion(rankings)
    ordered = sorted(scores, key=scores.get, reverse=True)
    winner = ordered[0] if ordered else classifier_runbook
    record = {}
    if winner:
        record = _loads(registry.call("resolver", "get_runbook", {"runbook_id": winner}))

    ranked = []
    for runbook_id in ordered[:3]:
        meta = titles.get(runbook_id, {})
        ranked.append(
            {
                "runbook_id": runbook_id,
                "title": meta.get("title") or record.get("title", ""),
                "category": meta.get("category") or record.get("category", ""),
                "score": round(scores.get(runbook_id, 0.0), 4),
            }
        )

    severity, severity_rationale = assess_severity(
        "\n".join([incident.title, incident.description, incident.logs]),
        incident.environment,
    )
    typical = record.get("default_severity", "")
    if typical:
        severity_rationale = f"{severity_rationale} The matched runbook's typical severity is {typical}."

    return {
        "engine": "local",
        "notes": [],
        "classifier_category": classifier_category,
        "classifier_runbook_id": classifier_runbook,
        "classifier_confidence": classifier_confidence,
        "classifier_rationale": classifier_rationale,
        "category": record.get("category", classifier_category or "unknown"),
        "severity": severity,
        "severity_rationale": severity_rationale,
        "confidence": _confidence(scores, winner),
        "runbook_id": record.get("runbook_id", winner),
        "runbook_title": record.get("title", ""),
        "runbook_typical_severity": typical,
        "root_cause": record.get("root_cause", ""),
        "ranked_runbooks": ranked,
        "log_summary": log_summary,
        "signatures": signatures,
        "evidence": evidence,
        "steps": record.get("steps", []),
    }
