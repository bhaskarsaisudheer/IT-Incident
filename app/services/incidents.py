import json
import threading
from pathlib import Path

from app.config import get_settings

_LOCK = threading.Lock()


def _path() -> Path:
    return Path(get_settings().incident_db)


def list_incidents() -> list[dict]:
    path = _path()
    if not path.exists():
        return []
    return json.loads(path.read_text())


def get_incident(incident_id: str) -> dict | None:
    for item in list_incidents():
        if item.get("id") == incident_id:
            return item
    return None


def save_incident(report: dict) -> dict:
    with _LOCK:
        items = [item for item in list_incidents() if item.get("id") != report["id"]]
        items.append(report)
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(items, indent=2))
    return report
