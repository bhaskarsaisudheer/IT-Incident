"""Built-in runbooks and closed historical incidents.

Runbook text is rendered to PDF and re-read from those PDFs during ingest.
Agents do not read this module at triage time.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    text: str
    tool: str | None = None


@dataclass(frozen=True)
class Runbook:
    runbook_id: str
    title: str
    category: str
    default_severity: str
    services: tuple[str, ...]
    symptoms: str
    root_cause: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class HistoricalIncident:
    incident_id: str
    title: str
    summary: str
    service: str
    category: str
    severity: str
    resolution: str


RUNBOOKS: tuple[Runbook, ...] = (
    Runbook(
        runbook_id="RB-DB-001",
        title="PostgreSQL connection pool exhaustion",
        category="database",
        default_severity="high",
        services=("payments-api", "checkout-api", "orders-db"),
        symptoms=(
            "Checkout and payment calls stall while waiting on Postgres. "
            "Application logs show HikariPool - Connection is not available, request timed out. "
            "The database log shows FATAL: remaining connection slots are reserved for "
            "superuser connections and FATAL: too many connections for role app. "
            "Active backends sit at max_connections. New checkouts queue until the pool timeout. "
            "This pattern is connection pool exhaustion, not slow SQL and not replication delay."
        ),
        root_cause=(
            "The application opened more database sessions than Postgres will accept. "
            "Typical causes are a pool size set above max_connections, a leak of sessions "
            "during retries, or a sudden scale-out of payments-api. Superuser slots are all "
            "that remain, so even health checks start failing."
        ),
        steps=(
            Step("Count backends and confirm HikariPool timeouts plus remaining connection slots in the database log."),
            Step("Restart payments-api one replica at a time so leaked sessions drain.", "restart_service"),
            Step("Lower the pool size, then scale the API only after free database slots return.", "scale_service"),
            Step("Reserve superuser connections and alert when backends pass 80 percent of max_connections."),
        ),
    ),
    Runbook(
        runbook_id="RB-DB-002",
        title="PostgreSQL replication lag and replica conflict",
        category="database",
        default_severity="high",
        services=("orders-db", "catalog-db"),
        symptoms=(
            "Reads from the streaming replica time out while the primary still accepts writes. "
            "Replica logs show conflict with recovery and canceling statement due to replication lag. "
            "WAL keeps growing on the primary. pg_stat_replication reports replay lag climbing "
            "for the streaming replica. Dashboards that read the replica serve stale orders."
        ),
        root_cause=(
            "The streaming replica cannot apply WAL as fast as the primary produces it, or hot "
            "standby queries conflict with recovery. Readers see stale data and then errors. "
            "The primary can still look healthy, which hides the lag."
        ),
        steps=(
            Step("Measure replication lag and confirm conflict with recovery on the streaming replica."),
            Step("Promote the streaming replica if the primary is stalled and WAL apply is not catching up.", "failover_database"),
            Step("Rebuild the former primary as a replica and confirm WAL replay is current."),
        ),
    ),
    Runbook(
        runbook_id="RB-STO-001",
        title="Disk full and inode exhaustion on the node",
        category="storage",
        default_severity="critical",
        services=("checkout-api", "edge-proxy"),
        symptoms=(
            "Processes fail writes even though the service process is running. "
            "Kernel and dockerd logs show No space left on device. "
            "The overlay filesystem under /var/lib/docker reports inode exhaustion as well as a full data volume. "
            "Image pulls, log rotation, and health files cannot be created. "
            "Clients may see gateway errors only because the node can no longer write."
        ),
        root_cause=(
            "The node filesystem or its inodes are exhausted. Container writable layers, "
            "unrotated logs, or abandoned images filled the overlay filesystem. "
            "The application is a victim of the full disk, not the origin of the failure."
        ),
        steps=(
            Step("Find the mount with No space left on device and check inodes on the overlay filesystem."),
            Step("Expand the volume or remove rotated logs and unused image layers on that mount.", "expand_disk"),
            Step("Confirm the filesystem is under 80 percent before allowing new replicas onto the node."),
        ),
    ),
    Runbook(
        runbook_id="RB-NET-001",
        title="DNS resolution failure",
        category="network",
        default_severity="high",
        services=("edge-proxy", "inventory-api"),
        symptoms=(
            "Workloads cannot resolve internal or public names. "
            "Resolver logs show NXDOMAIN for names that should exist, or SERVFAIL from the upstream resolver. "
            "Application logs show Temporary failure in name resolution when opening a client. "
            "Connections never start, so there is no HTTP status from the dependency."
        ),
        root_cause=(
            "The pod resolver or the upstream authoritative server is returning NXDOMAIN or SERVFAIL. "
            "A bad zone edit, a stale stub resolver, or an unreachable nameserver stops name resolution "
            "before the application can open a socket."
        ),
        steps=(
            Step("Confirm NXDOMAIN or SERVFAIL and Temporary failure in name resolution from the workload resolver."),
            Step("Flush the pod resolver cache and pin the known-good nameserver.", "clear_dns_cache"),
            Step("Restore the missing record and watch lookups succeed from a fresh pod."),
        ),
    ),
    Runbook(
        runbook_id="RB-NET-002",
        title="Expired TLS certificate on the edge",
        category="network",
        default_severity="critical",
        services=("public-gateway", "edge-proxy"),
        symptoms=(
            "Browsers and API clients fail the TLS handshake before any application request. "
            "Clients report x509: certificate has expired or is not yet valid. "
            "The ingress log shows certificate has expired for the public listener. "
            "HTTP health inside the cluster can still succeed because it never uses that certificate."
        ),
        root_cause=(
            "The certificate served by the public listener passed its not-after date, "
            "or the renewed secret was not loaded by the ingress controller. "
            "Clients correctly reject the handshake."
        ),
        steps=(
            Step("Confirm the public listener certificate has expired and that clients show an x509 verification error."),
            Step("Install the renewed certificate and reload the ingress controller.", "rotate_secret"),
            Step("Verify new handshakes succeed and the not-after date covers the next renewal window."),
        ),
    ),
    Runbook(
        runbook_id="RB-APP-001",
        title="Downstream timeout and gateway 502 or 504",
        category="application",
        default_severity="high",
        services=("checkout-api", "payments-api", "public-gateway"),
        symptoms=(
            "The public gateway returns 502 and 504 while the caller is healthy. "
            "Gateway logs show upstream timed out and connection reset by peer against one dependency. "
            "Other dependencies keep a normal success rate. "
            "The failure starts at the gateway only after the upstream exceeds the proxy read timeout."
        ),
        root_cause=(
            "A downstream service stopped answering inside the proxy timeout. "
            "The gateway converts that into 502 or 504. "
            "The caller is not out of memory, out of disk, or failing DNS; the named upstream is."
        ),
        steps=(
            Step("Split gateway 502 and 504 rates by upstream and confirm upstream timed out in the proxy log."),
            Step("Scale the failing downstream or shed noncritical traffic at the gateway.", "scale_service"),
            Step("Keep the circuit breaker open until that upstream error rate returns to baseline."),
        ),
    ),
    Runbook(
        runbook_id="RB-CMP-001",
        title="Kubernetes pod OOMKilled crash loop",
        category="compute",
        default_severity="high",
        services=("recommendations-api",),
        symptoms=(
            "A deployment restarts in a loop and never becomes Ready. "
            "kubectl describe shows Last State Terminated, Reason OOMKilled, Exit Code 137. "
            "The replica status is CrashLoopBackOff. "
            "The node kernel log shows a cgroup out of memory kill for that container id. "
            "CPU can look idle because the process is dead."
        ),
        root_cause=(
            "The container exceeded its memory limit and the cgroup killed it. "
            "Kubernetes restarts it, the heap grows to the same limit, and CrashLoopBackOff continues. "
            "This is memory termination, not a CPU throttle and not an application exception loop."
        ),
        steps=(
            Step("Confirm OOMKilled, exit 137, and CrashLoopBackOff, plus the cgroup out of memory line."),
            Step("Raise the memory limit and roll the deployment.", "restart_service"),
            Step("If the limit was already sized for peak, capture a heap profile before the next kill."),
        ),
    ),
    Runbook(
        runbook_id="RB-CMP-002",
        title="CPU saturation and GC thrash",
        category="compute",
        default_severity="medium",
        services=("search-api",),
        symptoms=(
            "Latency climbs while the process stays alive and restarts do not occur. "
            "The JVM or runtime logs GC overhead limit exceeded and long stop-the-world pauses. "
            "The container insight shows CPU throttling against the cgroup quota. "
            "Request threads sit runnable. There is no kill event and no exit 137."
        ),
        root_cause=(
            "Allocation rate or a tight CPU limit forces continuous garbage collection. "
            "GC overhead limit exceeded means the runtime is spending almost all cycles collecting. "
            "The service is saturated, not crash-looping."
        ),
        steps=(
            Step("Confirm GC overhead limit exceeded and CPU throttling while the process stays up."),
            Step("Add replicas or raise the CPU limit, then recycle one instance.", "scale_service"),
            Step("Schedule a heap review if the allocation rate caused the collection storm."),
        ),
    ),
    Runbook(
        runbook_id="RB-SEC-001",
        title="Credential stuffing and password spraying",
        category="security",
        default_severity="critical",
        services=("auth-api", "login-web"),
        symptoms=(
            "Authentication failures jump by orders of magnitude from many source addresses. "
            "Detection shows password spraying across many accounts and credential stuffing of known pairs. "
            "Impossible travel alerts fire for accounts that also failed from the same networks. "
            "The auth log records an auth failure burst that does not match normal user mistakes. "
            "Successful logins from the corporate network can continue during the burst."
        ),
        root_cause=(
            "An external campaign is guessing or replaying passwords against login-web and auth-api. "
            "The identity provider is up. The failure mass is hostile traffic, not an outage of token issuance."
        ),
        steps=(
            Step("Confirm the auth failure burst, password spraying, credential stuffing, or impossible travel alerts."),
            Step("Invalidate sessions for affected accounts and force a password reset.", "rotate_secret"),
            Step("Rate-limit or block the attacking source ranges at the edge.", "apply_network_control"),
            Step("Send the source addresses and affected account count to the security on-call."),
        ),
    ),
    Runbook(
        runbook_id="RB-ID-001",
        title="Identity provider outage and token endpoint failure",
        category="identity",
        default_severity="critical",
        services=("login-web", "auth-gateway"),
        symptoms=(
            "Interactive login and service-token exchange fail together. "
            "The auth gateway log shows OIDC discovery failed and the token endpoint returned HTTP 503. "
            "Applications that redeem codes log invalid_grant or unable to fetch signing keys. "
            "Passwords are not being sprayed; a single dependency, the identity provider, is failing."
        ),
        root_cause=(
            "The identity provider is unavailable or serving a stale OIDC discovery document. "
            "The token endpoint returns 503 or the gateway cannot validate tokens, so every login fails closed. "
            "This is an identity dependency outage, not a password attack."
        ),
        steps=(
            Step("Confirm OIDC discovery failure, token endpoint HTTP 503, or invalid_grant from the auth gateway."),
            Step("Fail over to the last known signing keys only if those keys are still inside their validity window."),
            Step("Restart the auth gateway after the identity provider recovers so discovery refreshes.", "restart_service"),
            Step("Tell support that login depends on the identity provider and local passwords are not the path."),
        ),
    ),
)


HISTORY: tuple[HistoricalIncident, ...] = (
    HistoricalIncident(
        "H-1001",
        "Payments pool saturated during a flash sale",
        "HikariPool timeouts and remaining connection slots on orders-db during a sale. Too many connections from payments-api.",
        "payments-api",
        "database",
        "critical",
        "Restarted API replicas and cut pool size from 50 to 20.",
    ),
    HistoricalIncident(
        "H-1002",
        "Nightly job leaked Postgres sessions",
        "A batch job left sessions open until too many connections. HikariPool on the job runner was not returning connections.",
        "orders-db",
        "database",
        "high",
        "Killed the job and added a session timeout.",
    ),
    HistoricalIncident(
        "H-1003",
        "Reporting replica lagged during reindex",
        "streaming replica showed replication lag and conflict with recovery while a reindex produced extra WAL.",
        "orders-db",
        "database",
        "high",
        "Paused the reindex and let WAL apply catch up.",
    ),
    HistoricalIncident(
        "H-1004",
        "Catalog replica diverged after a network blip",
        "catalog-db streaming replica stopped applying WAL. Replay lag grew for forty minutes.",
        "catalog-db",
        "database",
        "medium",
        "Rebuilt the replica from a fresh base backup.",
    ),
    HistoricalIncident(
        "H-1005",
        "Checkout node filled the docker volume",
        "No space left on device on the overlay filesystem. Inodes were exhausted by container layers.",
        "checkout-api",
        "storage",
        "critical",
        "Expanded the volume and pruned unused images.",
    ),
    HistoricalIncident(
        "H-1006",
        "Log shipper filled /var on edge nodes",
        "edge-proxy could not rotate logs. Kernel reported No space left on device.",
        "edge-proxy",
        "storage",
        "high",
        "Deleted stale journals and grew the disk.",
    ),
    HistoricalIncident(
        "H-1007",
        "Bad zone push returned NXDOMAIN",
        "inventory-api saw NXDOMAIN and Temporary failure in name resolution after a zone edit.",
        "inventory-api",
        "network",
        "high",
        "Reverted the zone and flushed the resolver cache.",
    ),
    HistoricalIncident(
        "H-1008",
        "Resolver SERVFAIL after nameserver maintenance",
        "edge-proxy resolver returned SERVFAIL for internal names.",
        "edge-proxy",
        "network",
        "high",
        "Pointed pods at the secondary nameserver.",
    ),
    HistoricalIncident(
        "H-1009",
        "Public certificate expired on the gateway",
        "x509 certificate has expired on public-gateway. Clients could not complete the handshake.",
        "public-gateway",
        "network",
        "critical",
        "Loaded the renewed certificate and reloaded ingress.",
    ),
    HistoricalIncident(
        "H-1010",
        "Staging ingress certificate lapsed",
        "Staging edge-proxy logged certificate has expired. Only the staging hostname was affected.",
        "edge-proxy",
        "network",
        "medium",
        "Renewed the staging certificate.",
    ),
    HistoricalIncident(
        "H-1011",
        "Payments upstream timed out at the gateway",
        "public-gateway returned 504. Log said upstream timed out and connection reset by peer from payments.",
        "public-gateway",
        "application",
        "high",
        "Scaled payments-api and raised the proxy read timeout slightly.",
    ),
    HistoricalIncident(
        "H-1012",
        "Inventory 502s after a bad deploy",
        "Gateway 502 with connection reset by peer against inventory-api.",
        "checkout-api",
        "application",
        "high",
        "Rolled inventory back and scaled it.",
    ),
    HistoricalIncident(
        "H-1013",
        "Recommendations memory limit too low",
        "recommendations-api CrashLoopBackOff with OOMKilled and cgroup out of memory.",
        "recommendations-api",
        "compute",
        "high",
        "Doubled the memory limit and rolled the deployment.",
    ),
    HistoricalIncident(
        "H-1014",
        "Search GC storm on a hot query",
        "search-api logged GC overhead limit exceeded and CPU throttling. No restarts.",
        "search-api",
        "compute",
        "medium",
        "Added two replicas and captured an allocation profile.",
    ),
    HistoricalIncident(
        "H-1015",
        "Password spraying against login",
        "auth failure burst with password spraying and impossible travel on a handful of accounts.",
        "auth-api",
        "security",
        "critical",
        "Blocked source ranges and forced resets on touched accounts.",
    ),
    HistoricalIncident(
        "H-1016",
        "Credential stuffing from a pasted breach",
        "credential stuffing of reused passwords produced an auth failure burst on login-web.",
        "login-web",
        "security",
        "critical",
        "Invalidated sessions and required a reset.",
    ),
    HistoricalIncident(
        "H-1017",
        "Corporate IdP token endpoint 503",
        "OIDC discovery failed and token endpoint returned 503. Clients saw invalid_grant.",
        "auth-gateway",
        "identity",
        "critical",
        "Failed over to the secondary identity provider and restarted the gateway.",
    ),
    HistoricalIncident(
        "H-1018",
        "Signing key rotation broke OIDC",
        "identity provider published new keys. Auth gateway cached the old discovery document and returned invalid_grant.",
        "login-web",
        "identity",
        "high",
        "Restarted the auth gateway to refresh OIDC discovery.",
    ),
)


def runbook_by_id(runbook_id: str) -> Runbook | None:
    for runbook in RUNBOOKS:
        if runbook.runbook_id == runbook_id:
            return runbook
    return None
