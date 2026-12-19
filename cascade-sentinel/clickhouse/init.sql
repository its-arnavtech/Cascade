CREATE TABLE IF NOT EXISTS default.poc_data_quality_metrics (
    pipeline_id String,
    metric_timestamp DateTime,
    is_valid UInt8,
    error_type String,
    latency_ms Float32,
    processed_records UInt32
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(metric_timestamp)
ORDER BY (pipeline_id, metric_timestamp);

-- Phase 2 Slice 1: Statistical Drift Engine (PSI + two-sample KS test)
CREATE TABLE IF NOT EXISTS default.drift_engine_metrics (
    pipeline_id String,
    window_ts DateTime,
    field_name String,
    psi_value Float64,
    ks_statistic Float64,
    ks_p_value Float64,
    drift_detected UInt8
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(window_ts)
ORDER BY (pipeline_id, field_name, window_ts);

-- Phase 2 Slice 2: Lineage Graph Processor. pipeline_id is an addition
-- beyond the originally specified columns -- Slice 3's ClickHouse tool
-- needs it to scope queries to the right pipeline.
CREATE TABLE IF NOT EXISTS default.lineage_incident_log (
    incident_id String,
    pipeline_id String,
    faulty_node String,
    blast_radius_nodes Array(String),
    trace_latency_ms Float64,
    detected_at DateTime
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(detected_at)
ORDER BY (faulty_node, detected_at);

-- Phase 2 Slice 3: Agent Resolution Layer's output. requires_approval is
-- always 1, hardcoded in application code, not derived from the LLM.
CREATE TABLE IF NOT EXISTS default.agent_recommendations (
    incident_id String,
    pipeline_id String,
    root_cause_summary String,
    recommended_action String,
    confidence Float64,
    requires_approval UInt8,
    created_at DateTime
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(created_at)
ORDER BY (incident_id, created_at);

-- Phase 2 Slice 4: Command Center approve action. This is the ONLY
-- effect of clicking "Approve" -- deny-by-default, no execution path.
CREATE TABLE IF NOT EXISTS default.remediation_approvals (
    incident_id String,
    approved_by String,
    approved_at DateTime
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(approved_at)
ORDER BY (incident_id, approved_at);

-- Phase 2 Slice 5: production schema (PDD Section 6). ADDITIVE --
-- poc_data_quality_metrics is untouched and still the table Phase 0/1's
-- tests and verify_poc.py depend on; contract_validation_daemon now
-- dual-writes both. ReplacingMergeTree(ingested_at) dedupes on
-- (pipeline_id, event_id, metric_timestamp) during merges, keeping the
-- most-recently-ingested row for a given key.
CREATE TABLE IF NOT EXISTS default.production_data_telemetry (
    pipeline_id String,
    event_id String,
    metric_timestamp DateTime,
    is_valid UInt8,
    error_type String,
    latency_ms Float32,
    schema_version String,
    ingested_at DateTime DEFAULT now()
) ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(metric_timestamp)
ORDER BY (pipeline_id, event_id, metric_timestamp);
