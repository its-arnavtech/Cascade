// Command Center API Gateway
// (PDD Section 2 -- Cascade Data Sentinel, Phase 2 Slice 4)
//
// Backs the React Command Center. Every read endpoint is a real
// ClickHouse query against tables already populated by Slices 1-3 --
// nothing here is mocked or hardcoded JSON. Uses ClickHouse's HTTP
// interface directly (no driver dependency), matching the pattern
// already proven for the Inbound Gateway's minimal-dependency approach.
//
// The approve endpoint is deliberately narrow: it INSERTs one row into
// remediation_approvals and does nothing else. No executor is called,
// no execution-trigger event is published, no other table is touched.
// This is the PDD's deny-by-default principle -- a real, persisted
// approval record, with zero destructive capability wired to it.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"strings"
)

type chRow = map[string]interface{}

var chHost string

func clickhouseURL(params map[string]string) string {
	u := url.URL{Scheme: "http", Host: chHost + ":8123", Path: "/"}
	q := u.Query()
	q.Set("default_format", "JSON")
	for k, v := range params {
		q.Set("param_"+k, v)
	}
	u.RawQuery = q.Encode()
	return u.String()
}

// queryClickHouse runs a SELECT (parameterized via {name:Type} placeholders
// in the query text, matching values passed in params -- ClickHouse's HTTP
// interface substitutes these server-side, avoiding manual SQL escaping)
// and returns the parsed "data" rows.
func queryClickHouse(ctx context.Context, query string, params map[string]string) ([]chRow, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, clickhouseURL(params), strings.NewReader(query))
	if err != nil {
		return nil, err
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("clickhouse error (%d): %s", resp.StatusCode, string(body))
	}
	var parsed struct {
		Data []chRow `json:"data"`
	}
	if err := json.Unmarshal(body, &parsed); err != nil {
		return nil, fmt.Errorf("failed to parse clickhouse response: %w", err)
	}
	return parsed.Data, nil
}

// execClickHouse runs a statement with no result set (INSERT). Same
// parameterization as queryClickHouse.
func execClickHouse(ctx context.Context, query string, params map[string]string) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, clickhouseURL(params), strings.NewReader(query))
	if err != nil {
		return err
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("clickhouse error (%d): %s", resp.StatusCode, string(body))
	}
	return nil
}

func writeJSON(w http.ResponseWriter, status int, v interface{}) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, err error) {
	log.Printf("error: %v", err)
	writeJSON(w, status, map[string]string{"error": err.Error()})
}

func withCORS(next http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
		w.Header().Set("Access-Control-Allow-Headers", "Content-Type")
		if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next(w, r)
	}
}

// GET /metrics/trends -- real aggregation over poc_data_quality_metrics
// (validation) and drift_engine_metrics (drift), bucketed by minute.
func metricsTrendsHandler(w http.ResponseWriter, r *http.Request) {
	validation, err := queryClickHouse(r.Context(), `
		SELECT toStartOfMinute(metric_timestamp) AS bucket,
		       avg(latency_ms) AS avg_latency_ms,
		       sum(is_valid = 0) AS invalid_count,
		       count() AS total_count
		FROM default.poc_data_quality_metrics
		GROUP BY bucket ORDER BY bucket`, nil)
	if err != nil {
		writeError(w, http.StatusBadGateway, err)
		return
	}

	drift, err := queryClickHouse(r.Context(), `
		SELECT toStartOfMinute(window_ts) AS bucket,
		       field_name,
		       avg(psi_value) AS avg_psi,
		       avg(ks_p_value) AS avg_ks_p,
		       sum(drift_detected) AS drift_flagged
		FROM default.drift_engine_metrics
		GROUP BY bucket, field_name ORDER BY bucket`, nil)
	if err != nil {
		writeError(w, http.StatusBadGateway, err)
		return
	}

	writeJSON(w, http.StatusOK, map[string]interface{}{
		"validation_trends": validation,
		"drift_trends":       drift,
	})
}

// GET /lineage/incidents -- real rows from lineage_incident_log. The 5-node
// graph SHAPE (checkout_service -> ... -> executive_revenue_dashboard) is
// fixed application topology, not incident data -- it lives in
// worker/lineage.py's build_poc_lineage() and is mirrored as a constant in
// the frontend, the same way a frontend knows how to lay out a fixed org
// chart while "who's on leave" comes from an API. This endpoint returns the
// part that's actually variable: which incidents affected which nodes.
func lineageIncidentsHandler(w http.ResponseWriter, r *http.Request) {
	rows, err := queryClickHouse(r.Context(), `
		SELECT incident_id, pipeline_id, faulty_node, blast_radius_nodes, trace_latency_ms, detected_at
		FROM default.lineage_incident_log
		ORDER BY detected_at DESC LIMIT 100`, nil)
	if err != nil {
		writeError(w, http.StatusBadGateway, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]interface{}{"incidents": rows})
}

// GET /recommendations -- real rows from agent_recommendations, left-joined
// against remediation_approvals so the UI can show approval status inline.
func recommendationsHandler(w http.ResponseWriter, r *http.Request) {
	rows, err := queryClickHouse(r.Context(), `
		SELECT ar.incident_id AS incident_id, ar.pipeline_id AS pipeline_id,
		       ar.root_cause_summary AS root_cause_summary,
		       ar.recommended_action AS recommended_action,
		       ar.confidence AS confidence, ar.requires_approval AS requires_approval,
		       ar.created_at AS created_at,
		       ra.approved_by AS approved_by, ra.approved_at AS approved_at
		FROM default.agent_recommendations ar
		LEFT JOIN default.remediation_approvals ra ON ar.incident_id = ra.incident_id
		ORDER BY ar.created_at DESC LIMIT 100`, nil)
	if err != nil {
		writeError(w, http.StatusBadGateway, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]interface{}{"recommendations": rows})
}

type approveRequest struct {
	ApprovedBy string `json:"approved_by"`
}

// POST /recommendations/{id}/approve -- records a real approval event.
// Deliberately does nothing else: no executor call, no execution-trigger
// publish, no write to any table other than remediation_approvals.
func approveRecommendationHandler(w http.ResponseWriter, r *http.Request) {
	incidentID := r.PathValue("id")
	if incidentID == "" {
		http.Error(w, "missing incident id", http.StatusBadRequest)
		return
	}

	var req approveRequest
	if body, err := io.ReadAll(r.Body); err == nil && len(body) > 0 {
		_ = json.Unmarshal(body, &req) // best-effort; malformed/empty body just means default approver
	}
	approvedBy := req.ApprovedBy
	if approvedBy == "" {
		approvedBy = "command-center-operator"
	}

	err := execClickHouse(r.Context(),
		`INSERT INTO default.remediation_approvals (incident_id, approved_by, approved_at)
		 VALUES ({incident_id:String}, {approved_by:String}, now())`,
		map[string]string{"incident_id": incidentID, "approved_by": approvedBy},
	)
	if err != nil {
		writeError(w, http.StatusBadGateway, err)
		return
	}

	writeJSON(w, http.StatusOK, map[string]interface{}{
		"status": "approved", "incident_id": incidentID, "approved_by": approvedBy,
	})
}

func healthzHandler(w http.ResponseWriter, r *http.Request) {
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("ok"))
}

func main() {
	chHost = os.Getenv("CASCADE_CLICKHOUSE_HOST")
	if chHost == "" {
		chHost = "localhost"
	}
	port := os.Getenv("PORT")
	if port == "" {
		port = "8090"
	}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /metrics/trends", withCORS(metricsTrendsHandler))
	mux.HandleFunc("GET /lineage/incidents", withCORS(lineageIncidentsHandler))
	mux.HandleFunc("GET /recommendations", withCORS(recommendationsHandler))
	mux.HandleFunc("POST /recommendations/{id}/approve", withCORS(approveRecommendationHandler))
	mux.HandleFunc("OPTIONS /recommendations/{id}/approve", withCORS(approveRecommendationHandler))
	mux.HandleFunc("GET /healthz", healthzHandler)

	log.Printf("Command Center API Gateway listening on :%s, ClickHouse @ %s:8123", port, chHost)
	log.Fatal(http.ListenAndServe(":"+port, mux))
}
