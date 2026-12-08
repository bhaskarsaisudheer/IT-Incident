from fastapi.testclient import TestClient

from app.agents.orchestrator import triage
from app.eval.cases import CASES
from app.eval.evaluate import evaluate
from app.guardrails.approval import decide
from app.main import app
from app.rag import store
from app.rag.ingest import ensure_index
from app.schemas import IncidentIn
from app.tools.registry import GuardrailError, call


def _incident(case: dict) -> IncidentIn:
    return IncidentIn(
        title=case["title"],
        description=case["description"],
        service=case["service"],
        environment=case["environment"],
        logs=case["logs"],
    )


def test_eval_cases_are_not_indexed():
    ensure_index()
    titles = store.history_titles()
    assert {case["title"] for case in CASES}.isdisjoint(titles)


def test_disk_full_is_not_left_as_a_gateway_timeout():
    case = next(item for item in CASES if item["id"] == "EV-STO-001-H")
    report = triage(_incident(case), engine="local", persist=False)
    assert report["classifier_runbook_id"] == "RB-APP-001"
    assert report["runbook_id"] == "RB-STO-001"
    assert report["category"] == "storage"
    assert report["severity"] == "critical"
    assert report["status"] == "awaiting_approval"
    assert report["execution_log"] == []


def test_approval_simulates_only_the_granted_tool():
    case = next(item for item in CASES if item["id"] == "EV-STO-001-A")
    report = triage(_incident(case), engine="local", persist=True)
    with pytest_raises_blocked():
        call("executor", "expand_disk", {"service": "checkout-api", "reason": "before approval"})
    approved = decide(report["id"], "approve", "oncall.lead", "disk confirmed")
    assert approved["status"] == "approved"
    assert any(item.get("tool") == "expand_disk" and item.get("simulated") for item in approved["execution_log"])
    rejected = triage(_incident(case), engine="local", persist=True)
    rejected = decide(rejected["id"], "reject", "oncall.lead", "not now")
    assert rejected["status"] == "rejected"
    assert rejected["execution_log"] == []


def pytest_raises_blocked():
    import pytest

    return pytest.raises(GuardrailError)


def test_held_out_accuracy_clears_the_bar():
    summary = evaluate()
    assert summary["n"] == 30
    assert summary["triage_accuracy"] >= 0.8
    assert summary["misleading_rescue_rate"] >= 0.7


def test_api_triage_and_approval():
    client = TestClient(app)
    case = next(item for item in CASES if item["id"] == "EV-STO-001-H")
    response = client.post(
        "/api/triage",
        json={
            "title": case["title"],
            "description": case["description"],
            "service": case["service"],
            "environment": case["environment"],
            "logs": case["logs"],
            "engine": "local",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["runbook_id"] == "RB-STO-001"
    decision = client.post(
        f"/api/incidents/{body['id']}/approval",
        json={"decision": "approve", "approver": "oncall.lead", "note": "confirmed on the node"},
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "approved"
    checks = client.get("/api/guardrails/self-check")
    assert checks.status_code == 200
    assert all(item["status"] == "blocked" for item in checks.json()["checks"])
