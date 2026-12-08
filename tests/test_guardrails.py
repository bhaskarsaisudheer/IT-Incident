import pytest

from app.agents.ranking import reciprocal_rank_fusion
from app.agents.severity import assess_severity
from app.knowledge.catalog import RUNBOOKS
from app.rag.parse import parse_runbook_text
from app.rag.pdf import render_runbook, write_pdf
from app.rag.pdf_read import read_pdf
from app.tools.registry import GuardrailError, approval_grant, call


def test_severity_rubric():
    assert assess_severity("This affects all customers.", "production")[0] == "critical"
    assert assess_severity("This affects many customers.", "production")[0] == "high"
    assert assess_severity("This affects a subset of customers.", "production")[0] == "medium"
    assert assess_severity("This affects one user.", "production")[0] == "low"
    assert assess_severity("password spraying reached staging", "staging")[0] == "high"
    assert assess_severity("The service is down for all customers.", "staging")[0] == "medium"


def test_signature_weight_beats_a_misleading_ticket():
    scores = reciprocal_rank_fusion([(3.0, ["RB-STO-001"]), (1.0, ["RB-APP-001"])])
    assert max(scores, key=scores.get) == "RB-STO-001"


def test_allow_list_blocks_cross_agent_and_ungranted_tools():
    with pytest.raises(GuardrailError):
        call("classifier", "restart_service", {"service": "payments-api", "reason": "no"})
    with pytest.raises(GuardrailError):
        call("log_analyst", "search_runbooks", {"query": "disk"})
    with pytest.raises(GuardrailError):
        call("resolver", "rotate_secret", {"service": "public-gateway", "reason": "no"})
    with pytest.raises(GuardrailError):
        call("executor", "expand_disk", {"service": "checkout-api", "reason": "no"})


def test_executor_runs_only_inside_an_approval_grant():
    with approval_grant({"restart_service"}):
        raw = call("executor", "restart_service", {"service": "payments-api", "reason": "approved test"})
    assert '"simulated": true' in raw
    with pytest.raises(GuardrailError):
        with approval_grant({"restart_service"}):
            call("executor", "expand_disk", {"service": "checkout-api", "reason": "not granted"})


def test_pdf_roundtrip_preserves_runbook_markers(tmp_path):
    runbook = RUNBOOKS[0]
    pdf_path = tmp_path / "runbook.pdf"
    write_pdf(pdf_path, render_runbook(runbook))
    extracted = read_pdf(pdf_path)
    parsed = parse_runbook_text(extracted)
    assert "HikariPool" in extracted
    assert parsed["runbook_id"] == "RB-DB-001"
    assert parsed["category"] == "database"
    assert any(step["suggested_tool"] == "restart_service" for step in parsed["steps"])
    assert any(not step["requires_approval"] for step in parsed["steps"])
