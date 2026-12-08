"""Human approval gate. Operational tools run only inside this grant."""

import hmac
import json
from datetime import datetime, timezone

from app.config import get_settings
from app.errors import ConflictError, NotFoundError, UnauthorizedError
from app.services.incidents import get_incident, save_incident
from app.tools.registry import GuardrailError, approval_grant, call, trace_scope


def _authorize(token: str | None) -> None:
    expected = get_settings().approval_token
    if not expected:
        return
    supplied = token or ""
    if not hmac.compare_digest(supplied, expected):
        raise UnauthorizedError("Approval token is missing or incorrect.")


def decide(incident_id: str, decision: str, approver: str, note: str = "", token: str | None = None) -> dict:
    _authorize(token)
    incident = get_incident(incident_id)
    if incident is None:
        raise NotFoundError(f"Incident {incident_id} was not found.")
    if incident.get("status") != "awaiting_approval":
        raise ConflictError(f"Incident is {incident.get('status')}, not awaiting approval.")
    if decision not in {"approve", "reject"}:
        raise ConflictError("Decision must be approve or reject.")

    incident["approval"] = {
        "decision": decision,
        "approver": approver,
        "note": note,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    if decision == "reject":
        incident["status"] = "rejected"
        return save_incident(incident)

    granted = {
        step["suggested_tool"]
        for step in incident.get("steps", [])
        if step.get("requires_approval") and step.get("suggested_tool")
    }
    execution = []
    with trace_scope() as trace:
        with approval_grant(granted):
            for step in incident.get("steps", []):
                if not step.get("requires_approval"):
                    continue
                tool = step.get("suggested_tool")
                if not tool:
                    execution.append(
                        {
                            "step": step["order"],
                            "manual": True,
                            "action": step["action"],
                            "result": "Acknowledged for a person to perform. No tool was run.",
                        }
                    )
                    continue
                try:
                    raw = call(
                        "executor",
                        tool,
                        {"service": incident["service"], "reason": step["action"][:500]},
                    )
                except GuardrailError as exc:
                    execution.append({"step": step["order"], "blocked": True, "tool": tool, "reason": str(exc)})
                    continue
                payload = json.loads(raw)
                execution.append({"step": step["order"], **payload})
        incident.setdefault("tool_trace", []).extend(dict(item) for item in trace)
    incident["execution_log"] = execution
    incident["status"] = "approved"
    return save_incident(incident)
