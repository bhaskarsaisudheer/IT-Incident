"""Turn extracted PDF text back into a runbook record."""

import re

from app.tools.names import EXECUTOR_TOOLS

_STRUCTURAL = re.compile(
    r"^(Runbook-ID:|Title:|Category:|Default-Severity:|Services:|Symptoms|Root cause|Resolution|\d+\.\s)"
)
_STEP = re.compile(r"^(\d+)\.\s+(?:APPROVAL\s+([a-z_]+)\s+-\s+)?(.+)$")
_HEADERS = {
    "Runbook-ID": "runbook_id",
    "Title": "title",
    "Category": "category",
    "Default-Severity": "default_severity",
    "Services": "services",
}


def unwrap_pdf_text(text: str) -> str:
    merged: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if not merged or _STRUCTURAL.match(line):
            merged.append(line)
        else:
            merged[-1] = f"{merged[-1]} {line}"
    return "\n".join(merged)


def _section(text: str, start: str, end: str | None) -> str:
    if end:
        pattern = rf"^{re.escape(start)}\n(.*?)(?=^{re.escape(end)}\n|\Z)"
    else:
        pattern = rf"^{re.escape(start)}\n(.*)\Z"
    match = re.search(pattern, text, flags=re.S | re.M)
    return match.group(1).strip() if match else ""


def parse_steps(resolution: str) -> list[dict]:
    steps = []
    for line in resolution.splitlines():
        match = _STEP.match(line.strip())
        if not match:
            continue
        tool = match.group(2)
        requires = tool is not None
        if tool and tool not in EXECUTOR_TOOLS:
            tool = None
            requires = True
        steps.append(
            {
                "order": int(match.group(1)),
                "action": match.group(3).strip(),
                "risk": "high" if requires else "low",
                "requires_approval": requires,
                "suggested_tool": tool,
            }
        )
    return steps


def parse_runbook_text(text: str, fallback: dict | None = None) -> dict:
    normalized = unwrap_pdf_text(text)
    fields: dict[str, str] = {}
    for label, key in _HEADERS.items():
        match = re.search(rf"^{label}:\s*(.+)$", normalized, flags=re.M)
        if match:
            fields[key] = match.group(1).strip()
    fallback = fallback or {}
    runbook_id = fields.get("runbook_id") or fallback.get("runbook_id")
    title = fields.get("title") or fallback.get("title")
    category = (fields.get("category") or fallback.get("category") or "").strip().lower()
    if not runbook_id or not title or not category:
        raise ValueError("PDF is missing Runbook-ID, Title, or Category, and no override was provided.")
    services_raw = fields.get("services") or fallback.get("services") or ""
    services = [part.strip() for part in services_raw.split(",") if part.strip()]
    steps = parse_steps(_section(normalized, "Resolution", None))
    if not steps:
        steps = [
            {
                "order": 1,
                "action": "Review the uploaded runbook with the service owner before changing anything.",
                "risk": "high",
                "requires_approval": True,
                "suggested_tool": None,
            }
        ]
    return {
        "runbook_id": runbook_id,
        "title": title,
        "category": category,
        "default_severity": (fields.get("default_severity") or "medium").lower(),
        "services": services,
        "symptoms": _section(normalized, "Symptoms", "Root cause"),
        "root_cause": _section(normalized, "Root cause", "Resolution"),
        "steps": steps,
        "text": normalized,
    }
