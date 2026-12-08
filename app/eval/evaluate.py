"""Score the local crew on held-out incidents.

The cases are not indexed. Accuracy is root-cause runbook, category, and severity together.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.config import get_settings
from app.eval.cases import CASES
from app.schemas import IncidentIn
from app.agents.orchestrator import triage


def results_path() -> Path:
    return Path(get_settings().incident_db).parent / "eval_results.json"


def evaluate() -> dict:
    rows = []
    for case in CASES:
        report = triage(
            IncidentIn(
                title=case["title"],
                description=case["description"],
                service=case["service"],
                environment=case["environment"],
                logs=case["logs"],
            ),
            engine="local",
            persist=False,
        )
        runbook_ok = report["runbook_id"] == case["expected_runbook_id"]
        category_ok = report["category"] == case["expected_category"]
        severity_ok = report["severity"] == case["expected_severity"]
        classifier_ok = report["classifier_runbook_id"] == case["expected_runbook_id"]
        rows.append(
            {
                "id": case["id"],
                "difficulty": case["difficulty"],
                "expected_runbook_id": case["expected_runbook_id"],
                "predicted_runbook_id": report["runbook_id"],
                "classifier_runbook_id": report["classifier_runbook_id"],
                "expected_category": case["expected_category"],
                "predicted_category": report["category"],
                "expected_severity": case["expected_severity"],
                "predicted_severity": report["severity"],
                "runbook_ok": runbook_ok,
                "category_ok": category_ok,
                "severity_ok": severity_ok,
                "triage_ok": runbook_ok and category_ok and severity_ok,
                "classifier_ok": classifier_ok,
                "rescued": case["difficulty"] == "misleading" and runbook_ok and not classifier_ok,
            }
        )

    def rate(items: list[dict], key: str) -> float:
        if not items:
            return 0.0
        return round(sum(1 for item in items if item[key]) / len(items), 4)

    misleading = [row for row in rows if row["difficulty"] == "misleading"]
    summary = {
        "n": len(rows),
        "triage_accuracy": rate(rows, "triage_ok"),
        "root_cause_accuracy": rate(rows, "runbook_ok"),
        "category_accuracy": rate(rows, "category_ok"),
        "severity_accuracy": rate(rows, "severity_ok"),
        "classifier_only_accuracy": rate(rows, "classifier_ok"),
        "misleading_n": len(misleading),
        "misleading_root_cause_accuracy": rate(misleading, "runbook_ok"),
        "misleading_rescue_rate": rate(misleading, "rescued"),
        "engine": "local",
        "misses": [row for row in rows if not row["triage_ok"]],
    }
    path = results_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2))
    summary["results_path"] = str(path)
    return summary


def format_summary(summary: dict) -> str:
    percent = round(summary["triage_accuracy"] * 100, 1)
    lines = [
        f"Incidents: {summary['n']}",
        f"Triage accuracy (runbook + category + severity): {percent}%",
        f"Root-cause accuracy: {summary['root_cause_accuracy'] * 100:.1f}%",
        f"Category accuracy: {summary['category_accuracy'] * 100:.1f}%",
        f"Severity accuracy: {summary['severity_accuracy'] * 100:.1f}%",
        f"Ticket-only classifier accuracy: {summary['classifier_only_accuracy'] * 100:.1f}%",
        (
            "Misleading tickets corrected by log analysis: "
            f"{summary['misleading_rescue_rate'] * 100:.1f}% of {summary['misleading_n']}"
        ),
        (
            f"Resume line: evaluated triage accuracy on {summary['n']} incidents "
            f"({percent}%)."
        ),
    ]
    if summary["misses"]:
        lines.append("Misses:")
        for miss in summary["misses"]:
            lines.append(
                "  {id}: expected {expected_runbook_id}/{expected_severity}, "
                "got {predicted_runbook_id}/{predicted_severity}, "
                "classifier {classifier_runbook_id}".format(**miss)
            )
    return "\n".join(lines)


def main() -> None:
    summary = evaluate()
    print(format_summary(summary))
    print(f"Wrote {summary['results_path']}")


if __name__ == "__main__":
    main()
