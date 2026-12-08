"""Impact rubric used for incident severity.

Production:
- active attack or data loss -> critical
- "all customers" -> critical
- "many customers" -> high
- "subset of customers" -> medium
- "one user" -> low

Anything outside production is medium, or high when the text describes an attack or data loss.
Log text is included so a ticket that misstates the fault can still be raised when the logs show an attack.
"""

_ATTACK = (
    "password spraying",
    "credential stuffing",
    "security breach",
    "data loss",
    "data corruption",
)


def assess_severity(text: str, environment: str) -> tuple[str, str]:
    blob = text.lower()
    env = (environment or "production").strip().lower()
    attack = next((phrase for phrase in _ATTACK if phrase in blob), None)

    if env != "production":
        if attack:
            return "high", f"Non-production report describes '{attack}', so severity is high rather than critical."
        return "medium", "The environment is not production, so a real breakage is capped at medium."

    if attack:
        return "critical", f"Production report describes '{attack}'."
    if "all customers" in blob:
        return "critical", "Production impact covers all customers."
    if "many customers" in blob:
        return "high", "Production impact covers many customers."
    if "subset of customers" in blob:
        return "medium", "Production impact is limited to a subset of customers."
    if "one user" in blob:
        return "low", "Only one user is affected."
    return "medium", "Production report has no stronger impact phrase, so severity stays medium."
