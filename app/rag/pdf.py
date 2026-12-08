import textwrap
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.knowledge.catalog import Runbook


def render_runbook(runbook: Runbook) -> str:
    steps = []
    for index, step in enumerate(runbook.steps, start=1):
        if step.tool:
            steps.append(f"{index}. APPROVAL {step.tool} - {step.text}")
        else:
            steps.append(f"{index}. {step.text}")
    return (
        f"Runbook-ID: {runbook.runbook_id}\n"
        f"Title: {runbook.title}\n"
        f"Category: {runbook.category}\n"
        f"Default-Severity: {runbook.default_severity}\n"
        f"Services: {', '.join(runbook.services)}\n"
        f"Symptoms\n{runbook.symptoms}\n"
        f"Root cause\n{runbook.root_cause}\n"
        f"Resolution\n" + "\n".join(steps) + "\n"
    )


def write_pdf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(path), pagesize=letter)
    y = 750
    pdf.setFont("Helvetica", 10)
    for paragraph in text.splitlines():
        parts = textwrap.wrap(paragraph, width=92) or [""]
        for part in parts:
            if y < 54:
                pdf.showPage()
                pdf.setFont("Helvetica", 10)
                y = 750
            pdf.drawString(54, y, part)
            y -= 13
        y -= 4
    pdf.save()
