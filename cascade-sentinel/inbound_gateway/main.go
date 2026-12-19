// Inbound Gateway
// (PDD Section 2 -- Cascade Data Sentinel, Phase 2 Slice 2)
//
// Small HTTP front door for retail.transactions.v1: validates that the
// generator's JSON envelope carries its required wrapper fields
// (event_id, timestamp, producer_service, payload), then forwards the
// RAW request body unchanged onto the topic -- no re-marshaling, so
// byte-for-byte identical to what a direct Kafka producer would have
// sent. Payload contents are not inspected; that is the Contract
// Validation Daemon's job downstream.
package main

import (
	"context"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"os"
	"sync/atomic"
	"time"

	"github.com/segmentio/kafka-go"
)

const topic = "retail.transactions.v1"

var requiredFields = []string{"event_id", "timestamp", "producer_service", "payload"}

var (
	writer    *kafka.Writer
	forwarded int64
	rejected  int64
)

func ingestHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}

	body, err := io.ReadAll(r.Body)
	defer r.Body.Close()
	if err != nil {
		http.Error(w, "failed to read request body", http.StatusBadRequest)
		return
	}

	var envelope map[string]interface{}
	if err := json.Unmarshal(body, &envelope); err != nil {
		atomic.AddInt64(&rejected, 1)
		http.Error(w, "invalid JSON body", http.StatusBadRequest)
		return
	}

	for _, field := range requiredFields {
		if _, ok := envelope[field]; !ok {
			atomic.AddInt64(&rejected, 1)
			http.Error(w, "missing required field: "+field, http.StatusBadRequest)
			return
		}
	}

	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()

	if err := writer.WriteMessages(ctx, kafka.Message{Value: body}); err != nil {
		log.Printf("failed to forward message to %s: %v", topic, err)
		http.Error(w, "failed to forward message to kafka", http.StatusBadGateway)
		return
	}

	n := atomic.AddInt64(&forwarded, 1)
	if n%100 == 0 {
		log.Printf("[forwarded=%d rejected=%d]", n, atomic.LoadInt64(&rejected))
	}

	w.WriteHeader(http.StatusAccepted)
	_, _ = w.Write([]byte(`{"status":"forwarded"}`))
}

func healthzHandler(w http.ResponseWriter, r *http.Request) {
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("ok"))
}

func main() {
	broker := os.Getenv("CASCADE_BROKER")
	if broker == "" {
		broker = "localhost:9092"
	}

	port := os.Getenv("PORT")
	if port == "" {
		port = "8080"
	}

	writer = &kafka.Writer{
		Addr:     kafka.TCP(broker),
		Topic:    topic,
		Balancer: &kafka.LeastBytes{},
		// Default BatchTimeout is 1s: synchronous single-message
		// WriteMessages calls (like ours, one per HTTP request) block
		// until the batch timer fires when volume never fills a batch by
		// count. A short timeout keeps per-request latency close to the
		// actual network/broker round trip instead of ~1s per message.
		BatchTimeout: 10 * time.Millisecond,
	}
	defer writer.Close()

	http.HandleFunc("/ingest", ingestHandler)
	http.HandleFunc("/healthz", healthzHandler)

	log.Printf("Inbound Gateway listening on :%s, forwarding '%s' to %s. POST /ingest to send.", port, topic, broker)
	log.Fatal(http.ListenAndServe(":"+port, nil))
}
