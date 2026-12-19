"""
NetworkX Data Lineage Graph Integration
(POC doc, Section 7 -- Cascade Data Sentinel)

Fixed 5-node topology for Phase 0. The production Lineage Graph
Processor (PDD Section 9) builds this dynamically from real pipeline
registration events; Phase 0 hardcodes it to isolate and validate the
graph-traversal logic on its own.
"""

import networkx as nx


def build_poc_lineage() -> nx.DiGraph:
    G = nx.DiGraph()

    G.add_node("checkout_service", type="producer", tier="tier-1")
    G.add_node("redpanda_topic_transactions", type="stream", tier="tier-1")
    G.add_node("cascade_sentinel_worker", type="observability_engine", tier="tier-1")
    G.add_node("clickhouse_analytics_vault", type="datastore", tier="tier-2")
    G.add_node("executive_revenue_dashboard", type="downstream_sink", tier="tier-3")

    G.add_edge("checkout_service", "redpanda_topic_transactions")
    G.add_edge("redpanda_topic_transactions", "cascade_sentinel_worker")
    G.add_edge("cascade_sentinel_worker", "clickhouse_analytics_vault")
    G.add_edge("clickhouse_analytics_vault", "executive_revenue_dashboard")

    return G


def trace_upstream_source(G: nx.DiGraph, faulty_node: str) -> list:
    """Returns the reverse edge path from faulty_node back to its producer."""
    return list(nx.edge_dfs(G, source=faulty_node, orientation="reverse"))


def calculate_blast_radius(G: nx.DiGraph, upstream_failed_node: str) -> list:
    """
    Forward traversal: every downstream node affected by a failure at
    upstream_failed_node. Mirrors ProductionLineageEngine.calculate_incident_blast_radius
    from the PDD (Section 9), kept here so Phase 0 can validate both
    directions of the graph with the same fixture.
    """
    if not G.has_node(upstream_failed_node):
        return []
    return list(nx.descendants(G, upstream_failed_node))
