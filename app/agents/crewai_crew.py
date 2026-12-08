"""Optional CrewAI crew over the same allow-listed tools.

Install with `pip install crewai` and set OPENAI_API_KEY, then call the API
with engine=crewai. A runbook id is kept only when a tool returned it.
"""

from __future__ import annotations

import json
import os

from app.agents.langchain_crew import _extract_json, _from_record
from app.agents.local import run_local, ticket_text
from app.config import get_settings
from app.errors import LlmUnavailable
from app.schemas import IncidentIn
from app.tools import registry


def run_crewai(incident: IncidentIn) -> dict:
    settings = get_settings()
    if not settings.openai_api_key:
        raise LlmUnavailable("CrewAI engine requires OPENAI_API_KEY.")
    os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)
    try:
        from crewai import Agent, Crew, Process, Task
        from crewai.tools import tool
    except ImportError as exc:
        raise LlmUnavailable(
            "CrewAI is not installed in this environment. Install it with: pip install crewai"
        ) from exc

    @tool("search_runbooks")
    def search_runbooks(query: str) -> str:
        """Search indexed PDF runbooks by symptom text and return matching runbook ids."""
        return registry.call("classifier", "search_runbooks", {"query": query, "k": 4})

    @tool("search_similar_incidents")
    def search_similar_incidents(query: str) -> str:
        """Search closed historical incidents that resemble the ticket."""
        return registry.call("classifier", "search_similar_incidents", {"query": query, "k": 3})

    @tool("search_logs")
    def search_logs(query: str) -> str:
        """Search indexed production logs for an error signature."""
        return registry.call("log_analyst", "search_logs", {"query": query, "service": incident.service, "k": 4})

    @tool("resolver_search_runbooks")
    def resolver_search_runbooks(query: str) -> str:
        """Search PDF runbooks while resolving the incident. Returns runbook ids."""
        return registry.call("resolver", "search_runbooks", {"query": query, "k": 4})

    @tool("get_runbook")
    def get_runbook(runbook_id: str) -> str:
        """Load root cause and approval-gated steps for one runbook id."""
        return registry.call("resolver", "get_runbook", {"runbook_id": runbook_id})

    classifier = Agent(
        role="Incident Classifier",
        goal="Choose a runbook id from retrieval only.",
        backstory="You triage IT incidents and you never restart systems yourself.",
        tools=[search_runbooks, search_similar_incidents],
        allow_delegation=False,
        verbose=False,
        llm=settings.openai_model,
    )
    analyst = Agent(
        role="Log Analyst",
        goal="Find evidence in production logs.",
        backstory="You read unstructured logs and quote what you find.",
        tools=[search_logs],
        allow_delegation=False,
        verbose=False,
        llm=settings.openai_model,
    )
    resolver = Agent(
        role="Resolution Advisor",
        goal="Pick the runbook that matches the logs and return its id.",
        backstory="You recommend steps from runbooks. Execution waits for a human.",
        tools=[resolver_search_runbooks, get_runbook],
        allow_delegation=False,
        verbose=False,
        llm=settings.openai_model,
    )
    ticket = ticket_text(incident)
    tasks = [
        Task(
            description=f"Classify this incident. Use your tools. Reply with JSON runbook_id, category, rationale.\n{ticket}",
            expected_output='JSON object with keys runbook_id, category, rationale.',
            agent=classifier,
        ),
        Task(
            description=f"Analyze the logs. Use search_logs. Reply with JSON summary and evidence.\n{ticket}\n{incident.logs}",
            expected_output='JSON object with keys summary and evidence.',
            agent=analyst,
        ),
        Task(
            description=(
                "Resolve the incident. Search runbooks, then get_runbook. "
                f"Prefer log errors over the ticket guess.\n{ticket}\n{incident.logs}"
            ),
            expected_output='JSON object with keys runbook_id and rationale.',
            agent=resolver,
        ),
    ]
    crew = Crew(agents=[classifier, analyst, resolver], tasks=tasks, process=Process.sequential, verbose=False)
    try:
        result = crew.kickoff()
    except Exception as exc:
        raise LlmUnavailable(f"CrewAI run failed: {exc}") from exc

    task_outputs = getattr(result, "tasks_output", None) or []
    texts = [str(getattr(item, "raw", item)) for item in task_outputs] or [str(result)]
    parsed = [_extract_json(text) or {} for text in texts]
    while len(parsed) < 3:
        parsed.append({})
    classifier_json, analyst_json, resolver_json = parsed[0], parsed[1], parsed[-1]
    seen = registry.observed_runbooks()
    notes = ["CrewAI crew."]
    final_id = resolver_json.get("runbook_id")
    classifier_id = classifier_json.get("runbook_id")
    if final_id not in seen or classifier_id not in seen:
        local = run_local(incident)
        local["engine"] = "crewai"
        local["notes"] = notes + ["Local crew filled in a decision CrewAI did not ground in tool output."]
        return local
    record = json.loads(registry.call("resolver", "get_runbook", {"runbook_id": final_id}))
    findings = _from_record(incident, record, classifier_json, analyst_json, notes)
    findings["engine"] = "crewai"
    return findings
