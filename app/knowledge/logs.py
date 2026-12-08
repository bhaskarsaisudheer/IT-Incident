"""Unstructured production-log samples.

Ingest writes these strings to data/logs and indexes the files it just wrote,
so retrieval sees the same bytes an operator would open on disk.
"""

def excerpt(filename: str, limit: int = 4) -> str:
    """Error lines from a sample log, used as the ticket attachment in eval cases."""
    lines = [line for line in LOGS[filename].splitlines() if " ERROR " in line]
    return "\n".join(lines[:limit])


LOG_SERVICES: dict[str, str] = {
    "payments-pool.log": "payments-api",
    "orders-replica.log": "orders-db",
    "checkout-disk.log": "checkout-api",
    "edge-dns.log": "edge-proxy",
    "ingress-tls.log": "public-gateway",
    "gateway-upstream.log": "public-gateway",
    "recommendations-oom.log": "recommendations-api",
    "search-gc.log": "search-api",
    "auth-spray.log": "auth-api",
    "login-idp.log": "login-web",
}

LOGS: dict[str, str] = {
    "payments-pool.log": """\
2026-04-02T10:14:01Z INFO  payments-api checkout request accepted cart=9182
2026-04-02T10:14:02Z INFO  hikari pool stats active=48 idle=0 pending=36
2026-04-02T10:14:08Z ERROR HikariPool - Connection is not available, request timed out after 30000ms
2026-04-02T10:14:08Z ERROR org.postgresql.util.PSQLException: FATAL: remaining connection slots are reserved for roles with the SUPERUSER attribute
2026-04-02T10:14:09Z ERROR postgres: FATAL: too many connections for role "app"
2026-04-02T10:14:11Z WARN  checkout handler failed dependency=orders-db
2026-04-02T10:14:20Z INFO  readiness probe still failing
""",
    "orders-replica.log": """\
2026-04-03T02:11:00Z INFO  primary accepting writes
2026-04-03T02:11:40Z WARN  streaming replica replay delay increased
2026-04-03T02:12:05Z ERROR canceling statement due to conflict with recovery
2026-04-03T02:12:06Z ERROR replication lag 184s on streaming replica orders-db-ro
2026-04-03T02:12:07Z ERROR WAL segment 00000001000000A2 still waiting to apply
2026-04-03T02:12:30Z INFO  primary connections stable
""",
    "checkout-disk.log": """\
2026-04-04T18:02:11Z INFO  kubelet container runtime is docker
2026-04-04T18:02:44Z INFO  checkout-api process is running pid=4412
2026-04-04T18:03:02Z ERROR kernel: No space left on device while writing overlay filesystem
2026-04-04T18:03:02Z ERROR dockerd: mkdir /var/lib/docker/overlay: no space left on device, inode exhaustion
2026-04-04T18:03:05Z WARN  health file could not be created
2026-04-04T18:03:12Z INFO  node condition DiskPressure=true
""",
    "edge-dns.log": """\
2026-04-05T09:00:01Z INFO  coredns serving cluster.local
2026-04-05T09:01:12Z ERROR NXDOMAIN for inventory.internal.svc
2026-04-05T09:01:13Z ERROR dial tcp: lookup inventory.internal.svc: Temporary failure in name resolution
2026-04-05T09:01:14Z ERROR upstream resolver returned SERVFAIL
2026-04-05T09:01:20Z INFO  cache size 1204
""",
    "ingress-tls.log": """\
2026-04-06T00:00:02Z INFO  ingress controller synced secrets
2026-04-06T00:01:18Z ERROR tls handshake error: x509: certificate has expired or is not yet valid
2026-04-06T00:01:18Z ERROR listener public-gateway certificate has expired notAfter=2026-04-05T23:59:59Z
2026-04-06T00:01:30Z INFO  cluster-internal http health returned 200
""",
    "gateway-upstream.log": """\
2026-04-07T15:22:01Z INFO  public-gateway request id=aa19 route=checkout
2026-04-07T15:22:08Z ERROR upstream timed out (110: connection timed out) while reading response header from upstream
2026-04-07T15:22:09Z ERROR connect() failed (104: connection reset by peer) while connecting to payments-api:8443
2026-04-07T15:22:09Z ERROR request failed status=504
2026-04-07T15:22:11Z INFO  catalog upstream status=200
""",
    "recommendations-oom.log": """\
2026-04-08T11:40:00Z INFO  recommendations-api starting
2026-04-08T11:41:12Z ERROR Memory cgroup out of memory: Killed process 88
2026-04-08T11:41:12Z ERROR Last State: Terminated Reason: OOMKilled Exit Code: 137
2026-04-08T11:41:40Z ERROR Back-off restarting failed container status=CrashLoopBackOff
2026-04-08T11:42:00Z INFO  cpu usage during kill was under 10 percent
""",
    "search-gc.log": """\
2026-04-09T13:05:00Z INFO  search-api ready
2026-04-09T13:08:44Z ERROR java.lang.OutOfMemoryError: GC overhead limit exceeded
2026-04-09T13:08:45Z WARN  container insight CPU throttling for 42s of the last minute
2026-04-09T13:08:46Z INFO  process still alive pid=2201 restarts=0
2026-04-09T13:09:10Z WARN  p99 latency 8000ms
""",
    "auth-spray.log": """\
2026-04-10T21:14:00Z INFO  auth-api normal traffic
2026-04-10T21:16:02Z ERROR auth failure burst 14000 failures in 60s from 900 source addresses
2026-04-10T21:16:03Z ERROR password spraying detected across 4000 accounts
2026-04-10T21:16:08Z ERROR impossible travel for account 4412 alongside the spraying sources
2026-04-10T21:16:20Z INFO  corporate IdP health check passed
2026-04-10T21:16:28Z WARN  credential stuffing pattern matched a known breach list
""",
    "login-idp.log": """\
2026-04-11T08:00:01Z INFO  auth gateway watching identity provider
2026-04-11T08:02:17Z ERROR OIDC discovery failed for https://idp.example.com/.well-known/openid-configuration
2026-04-11T08:02:18Z ERROR token endpoint returned HTTP 503
2026-04-11T08:02:19Z ERROR TokenExchangeException: invalid_grant
2026-04-11T08:02:30Z INFO  local account database is reachable
""",
}
