"""Operational tools. Agents are not on this list; only an approval grant can run them."""

EXECUTOR_TOOLS = frozenset(
    {
        "restart_service",
        "scale_service",
        "failover_database",
        "rotate_secret",
        "expand_disk",
        "clear_dns_cache",
        "apply_network_control",
    }
)

READ_TOOLS = frozenset(
    {
        "search_runbooks",
        "search_logs",
        "search_similar_incidents",
        "get_runbook",
    }
)
