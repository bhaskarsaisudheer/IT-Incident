"""Build PDFs and log files, then index their extracted text in Chroma."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import ROOT, get_settings
from app.knowledge.catalog import HISTORY, RUNBOOKS
from app.knowledge.logs import LOG_SERVICES, LOGS
from app.rag import store
from app.rag.embeddings import fit_vectorizer
from app.rag.parse import parse_runbook_text
from app.rag.pdf import render_runbook, write_pdf
from app.rag.pdf_read import read_pdf

PDF_DIR = ROOT / "data" / "runbooks" / "pdf"
LOG_DIR = ROOT / "data" / "logs"

MARKERS = {
    "RB-DB-001": "HikariPool",
    "RB-DB-002": "replication lag",
    "RB-STO-001": "No space left on device",
    "RB-NET-001": "NXDOMAIN",
    "RB-NET-002": "certificate has expired",
    "RB-APP-001": "upstream timed out",
    "RB-CMP-001": "OOMKilled",
    "RB-CMP-002": "GC overhead limit exceeded",
    "RB-SEC-001": "password spraying",
    "RB-ID-001": "invalid_grant",
}


def _materialize_builtin_pdfs() -> list[tuple[Path, dict | None]]:
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for runbook in RUNBOOKS:
        path = PDF_DIR / f"{runbook.runbook_id}.pdf"
        write_pdf(path, render_runbook(runbook))
        written.append((path, None))
    return written


def _upload_pdfs() -> list[tuple[Path, dict | None]]:
    upload_dir = Path(get_settings().upload_dir)
    if not upload_dir.exists():
        return []
    found = []
    for path in sorted(upload_dir.glob("*.pdf")):
        meta_path = path.with_suffix(".meta.json")
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else None
        found.append((path, meta))
    return found


def _materialize_logs() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in LOGS.items():
        (LOG_DIR / name).write_text(text)


def _log_documents() -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=80)
    documents: list[Document] = []
    for path in sorted(LOG_DIR.glob("*.log")):
        text = path.read_text(errors="replace")
        service = LOG_SERVICES.get(path.name, "unassigned")
        for index, chunk in enumerate(splitter.split_text(text)):
            documents.append(
                Document(
                    page_content=chunk,
                    metadata={"source": path.name, "service": service, "chunk": index},
                )
            )
    return documents


def rebuild_index() -> dict:
    with store._LOCK:
        pdfs = _materialize_builtin_pdfs() + _upload_pdfs()
        records = []
        runbook_docs: list[Document] = []
        seen_ids: set[str] = set()
        for path, fallback in pdfs:
            extracted = read_pdf(path)
            record = parse_runbook_text(extracted, fallback=fallback)
            record["source_pdf"] = path.name
            marker = MARKERS.get(record["runbook_id"])
            if marker and marker not in record["text"]:
                raise RuntimeError(f"{record['runbook_id']} PDF lost marker '{marker}' during extraction.")
            if record["runbook_id"] in seen_ids:
                raise RuntimeError(f"Duplicate runbook id {record['runbook_id']}.")
            seen_ids.add(record["runbook_id"])
            records.append(record)
            runbook_docs.append(
                Document(
                    page_content=record["text"],
                    metadata={
                        "runbook_id": record["runbook_id"],
                        "title": record["title"],
                        "category": record["category"],
                        "source": path.name,
                    },
                )
            )

        _materialize_logs()
        log_docs = _log_documents()
        history_docs = [
            Document(
                page_content=f"{item.title}\n{item.summary}\nResolution: {item.resolution}",
                metadata={
                    "incident_id": item.incident_id,
                    "title": item.title,
                    "category": item.category,
                    "severity": item.severity,
                    "service": item.service,
                    "source": "history",
                },
            )
            for item in HISTORY
        ]

        if get_settings().embedding_provider == "local":
            fit_vectorizer(
                [doc.page_content for doc in runbook_docs + log_docs + history_docs]
            )

        store.reset_client()
        store.delete_collections()
        store.write_records(records)
        store.add_documents(
            store.RUNBOOKS,
            [doc.metadata["runbook_id"] for doc in runbook_docs],
            [doc.page_content for doc in runbook_docs],
            [doc.metadata for doc in runbook_docs],
        )
        store.add_documents(
            store.LOGS,
            [f"{doc.metadata['source']}-{doc.metadata['chunk']}" for doc in log_docs],
            [doc.page_content for doc in log_docs],
            [doc.metadata for doc in log_docs],
        )
        store.add_documents(
            store.HISTORY,
            [doc.metadata["incident_id"] for doc in history_docs],
            [doc.page_content for doc in history_docs],
            [doc.metadata for doc in history_docs],
        )
        stats = {
            "embedding_provider": get_settings().embedding_provider,
            "runbooks": len(runbook_docs),
            "log_chunks": len(log_docs),
            "history": len(history_docs),
        }
        store.write_manifest(stats)
        return stats


def ensure_index() -> dict:
    if store.index_ready(len(RUNBOOKS)):
        manifest = store.read_manifest() or {}
        return manifest
    return rebuild_index()


def save_upload(runbook_id: str, title: str, category: str, filename: str, payload: bytes) -> dict:
    builtin = {item.runbook_id for item in RUNBOOKS}
    if runbook_id in builtin:
        raise ValueError(f"{runbook_id} is a built-in runbook and cannot be replaced.")
    upload_dir = Path(get_settings().upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = upload_dir / f"{runbook_id}.pdf"
    meta_path = upload_dir / f"{runbook_id}.meta.json"
    pdf_path.write_bytes(payload)
    meta_path.write_text(
        json.dumps(
            {
                "runbook_id": runbook_id,
                "title": title,
                "category": category,
                "original_filename": filename,
            }
        )
    )
    return rebuild_index()
