import os
import tempfile
from pathlib import Path

_root = Path(tempfile.mkdtemp(prefix="incident-triage-"))
os.environ["CHROMA_PATH"] = str(_root / "chroma")
os.environ["INCIDENT_DB"] = str(_root / "incidents.json")
os.environ["UPLOAD_DIR"] = str(_root / "uploads")
os.environ["TRIAGE_ENGINE"] = "local"
os.environ["EMBEDDING_PROVIDER"] = "local"
os.environ["APPROVAL_TOKEN"] = ""
os.environ["OPENAI_API_KEY"] = ""
