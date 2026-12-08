"""Chroma collections for runbooks, logs, and closed incidents."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config import get_settings
from app.rag.embeddings import build_embedding_function

RUNBOOKS = "runbooks"
LOGS = "logs"
HISTORY = "history"
COLLECTIONS = (RUNBOOKS, LOGS, HISTORY)

_LOCK = threading.RLock()
_client = None
_client_path: str | None = None


@dataclass
class Hit:
    doc_id: str
    text: str
    metadata: dict
    score: float


def chroma_dir() -> Path:
    path = Path(get_settings().chroma_path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_client():
    global _client, _client_path
    path = str(chroma_dir())
    if _client is None or _client_path != path:
        _client = chromadb.PersistentClient(
            path=path,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        _client_path = path
    return _client


def reset_client() -> None:
    global _client, _client_path
    _client = None
    _client_path = None


def records_path() -> Path:
    return chroma_dir() / "runbook_records.json"


def manifest_path() -> Path:
    return chroma_dir() / "manifest.json"


def write_records(records: list[dict]) -> None:
    records_path().write_text(json.dumps(records, indent=2))


def load_records() -> dict[str, dict]:
    path = records_path()
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return {item["runbook_id"]: item for item in data}


def write_manifest(stats: dict) -> None:
    manifest_path().write_text(json.dumps(stats, indent=2))


def read_manifest() -> dict | None:
    path = manifest_path()
    if not path.exists():
        return None
    return json.loads(path.read_text())


def _collection(name: str, create: bool = False):
    client = get_client()
    embedding = build_embedding_function()
    if create:
        return client.create_collection(
            name=name,
            embedding_function=embedding,
            metadata={"hnsw:space": "cosine"},
        )
    return client.get_collection(name=name, embedding_function=embedding)


def delete_collections() -> None:
    client = get_client()
    for name in COLLECTIONS:
        try:
            client.delete_collection(name)
        except Exception:
            continue


def add_documents(name: str, ids: list[str], documents: list[str], metadatas: list[dict]) -> None:
    if not ids:
        return
    collection = _collection(name, create=True)
    collection.add(ids=ids, documents=documents, metadatas=metadatas)


def count(name: str) -> int:
    with _LOCK:
        try:
            return _collection(name).count()
        except Exception:
            return 0


def index_ready(min_runbooks: int) -> bool:
    settings = get_settings()
    manifest = read_manifest()
    if not manifest or manifest.get("embedding_provider") != settings.embedding_provider:
        return False
    if settings.embedding_provider == "local" and not (chroma_dir() / "tfidf.joblib").exists():
        return False
    return count(RUNBOOKS) >= min_runbooks and count(LOGS) > 0 and count(HISTORY) > 0


def query(name: str, text: str, k: int = 4, where: dict | None = None) -> list[Hit]:
    with _LOCK:
        try:
            collection = _collection(name)
        except Exception:
            return []
        total = collection.count()
        if total == 0 or not text.strip():
            return []
        try:
            result = collection.query(
                query_texts=[text],
                n_results=min(k, total),
                where=where,
                include=["documents", "metadatas", "distances"],
            )
        except Exception:
            return []
    hits: list[Hit] = []
    ids = (result.get("ids") or [[]])[0]
    docs = (result.get("documents") or [[]])[0]
    metas = (result.get("metadatas") or [[]])[0]
    distances = (result.get("distances") or [[]])[0]
    for doc_id, doc, meta, distance in zip(ids, docs, metas, distances):
        score = 1.0 - float(distance)
        hits.append(Hit(doc_id=doc_id, text=doc or "", metadata=meta or {}, score=max(0.0, score)))
    return hits


def history_titles() -> set[str]:
    with _LOCK:
        try:
            collection = _collection(HISTORY)
        except Exception:
            return set()
        data = collection.get(include=["metadatas"])
    return {item.get("title", "") for item in (data.get("metadatas") or []) if item}
