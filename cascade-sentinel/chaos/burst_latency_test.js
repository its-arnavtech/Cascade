// High-Volume Burst Latency chaos scenario
// (PDD chaos matrix -- Cascade Data Sentinel, Phase 2 Slice 5)
//
// Bursts well-formed events at the Inbound Gateway's /ingest endpoint
// and lets contract_validation_daemon's own latency_ms measurements
// (written to poc_data_quality_metrics / production_data_telemetry)
// answer whether validation latency held up under load -- this script
// only generates the burst; verify_phase2_slice5.py's
// check_burst_latency_under_load queries ClickHouse afterward for
// records tagged producer_service='k6-burst-test'.
//
// Target: 50,000 req/s. On a local kind sandbox (Docker Desktop,
// --smp=1 Redpanda, modest per-pod resource requests throughout this
// stack) this is a genuinely demanding target relative to the
// environment it's running against -- report whatever real throughput
// k6 actually achieves; do not read a shortfall from k6's own summary
// as a script bug.
//
// Run: k6 run -e GATEWAY_URL=http://localhost:8080/ingest chaos/burst_latency_test.js

import http from 'k6/http';
import { check } from 'k6';

export const options = {
  scenarios: {
    burst: {
      executor: 'constant-arrival-rate',
      rate: 50000,
      timeUnit: '1s',
      duration: '10s',
      preAllocatedVUs: 2000,
      maxVUs: 5000,
    },
  },
  thresholds: {
    http_req_failed: ['rate<0.05'],
  },
};

const GATEWAY_URL = __ENV.GATEWAY_URL || 'http://localhost:8080/ingest';

export default function () {
  const payload = JSON.stringify({
    event_id: `k6-burst-${__VU}-${__ITER}-${Date.now()}`,
    timestamp: new Date().toISOString(),
    producer_service: 'k6-burst-test',
    payload: {
      transaction_id: `BURST-${__VU}-${__ITER}`,
      customer_id: `CUST-BURST-${__VU}`,
      revenue: Math.round(Math.random() * 50000) / 100,
      currency: 'USD',
      items_count: 1,
    },
  });

  const res = http.post(GATEWAY_URL, payload, {
    headers: { 'Content-Type': 'application/json' },
  });

  check(res, { 'status is 202': (r) => r.status === 202 });
}
