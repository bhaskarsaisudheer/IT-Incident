import re

from app.rag.embeddings import mean_idf

_SALIENT = re.compile(
    r"ERROR|FATAL|CRITICAL|OOMKilled|NXDOMAIN|SERVFAIL|CrashLoopBackOff|"
    r"certificate has expired|No space left|too many connections|HikariPool|"
    r"replication lag|invalid_grant|password spraying|GC overhead|"
    r"upstream timed out|connection reset by peer|conflict with recovery",
    re.IGNORECASE,
)


def select_signatures(log_text: str, limit: int = 4) -> list[str]:
    found: list[str] = []
    for raw in (log_text or "").splitlines():
        line = " ".join(raw.split())
        if len(line) < 12 or not _SALIENT.search(line):
            continue
        if line not in found:
            found.append(line[:500])
    found.sort(key=mean_idf, reverse=True)
    return found[:limit]
