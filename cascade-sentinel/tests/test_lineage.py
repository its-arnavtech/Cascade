import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from worker.lineage import build_poc_lineage, trace_upstream_source, calculate_blast_radius


def test_graph_has_five_nodes_and_four_edges():
    G = build_poc_lineage()
    assert G.number_of_nodes() == 5
    assert G.number_of_edges() == 4


def test_trace_upstream_reaches_checkout_service():
    G = build_poc_lineage()
    path = trace_upstream_source(G, "cascade_sentinel_worker")
    nodes_in_path = {node for edge in path for node in edge}
    assert "checkout_service" in nodes_in_path


def test_trace_upstream_latency_under_5ms():
    G = build_poc_lineage()
    start = time.perf_counter()
    trace_upstream_source(G, "cascade_sentinel_worker")
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    assert elapsed_ms < 5.0


def test_blast_radius_from_checkout_service_reaches_dashboard():
    G = build_poc_lineage()
    impacted = calculate_blast_radius(G, "checkout_service")
    assert "executive_revenue_dashboard" in impacted
    assert len(impacted) == 4  # every other node in the DAG


def test_blast_radius_unknown_node_returns_empty():
    G = build_poc_lineage()
    assert calculate_blast_radius(G, "nonexistent_node") == []
