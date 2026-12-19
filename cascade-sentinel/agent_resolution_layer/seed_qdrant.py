"""
Qdrant Runbook Seeding Script -- Agent Resolution Layer
(Phase 2 Slice 3; Slice 5 adds the data contract)

Qdrant has never been seeded in this project (Phase 0's docker-compose
comment even says so explicitly). This script embeds and stores a small
number of FIXTURE runbooks -- written for this project, illustrative
only, NOT sourced from any real incident history or operational
knowledge base -- so the agent's semantic retrieval tool has something
real to retrieve on its first run. Run this ONCE before the agent starts
(see infra/k8s/jobs/seed-qdrant-job.yaml).

Phase 2 Slice 5: also embeds the retail_billing_stream data contract
(contract_validation_daemon/contracts/retail_billing_stream.yaml) as a
fourth document, so the agent's retrieval tool can find the real
contract definition, not just runbook prose. Read from
CASCADE_CONTRACT_PATH (a ConfigMap-mounted copy in-cluster --
agent_resolution_layer's Docker build context can't reach outside its
own directory to the source file) with a couple of local-run fallback
paths; if none are found, the contract document is skipped with a
warning rather than failing the whole seed run.
"""

import os

import yaml
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer

QDRANT_HOST = os.environ.get("CASCADE_QDRANT_HOST", "localhost")
QDRANT_COLLECTION = "cascade_runbooks"
EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIM = 384  # all-MiniLM-L6-v2's output dimension

_CONTRACT_CANDIDATE_PATHS = [
    os.environ.get("CASCADE_CONTRACT_PATH"),
    "/contracts/retail_billing_stream.yaml",
    os.path.join(os.path.dirname(__file__), "..", "contract_validation_daemon",
                 "contracts", "retail_billing_stream.yaml"),
]


def _load_contract_document():
    """Renders the data contract as a natural-language document for semantic
    retrieval. Returns None (with a warning) if the YAML isn't reachable
    from any candidate path -- not a fatal error for the rest of seeding."""
    for path in _CONTRACT_CANDIDATE_PATHS:
        if path and os.path.isfile(path):
            with open(path, "r") as f:
                contract = yaml.safe_load(f)
            lines = [
                f"Data Contract: {contract['contract_id']} (version {contract['version']})",
                contract.get("description", "").strip(),
                "Fields:",
            ]
            for field in contract["fields"]:
                req = "required" if field.get("required") else "optional"
                constraints = field.get("constraints") or {}
                constraint_desc = f", constraints: {constraints}" if constraints else ""
                lines.append(f"  - {field['name']} ({field['type']}, {req}){constraint_desc}: "
                              f"{field.get('description', '')}")
            return {
                "title": f"Data Contract: {contract['contract_id']}",
                "text": "\n".join(lines),
            }
    print(f"WARNING: retail_billing_stream.yaml not found at any of {_CONTRACT_CANDIDATE_PATHS} "
          f"-- skipping contract document, seeding fixture runbooks only.")
    return None

# FIXTURE runbooks written for this project -- short and illustrative,
# matched to the two real anomaly types Cascade Sentinel actually
# produces (structural contract violations, revenue drift) plus one
# unrelated scenario for retrieval contrast. NOT real operational
# knowledge; do not treat these as production runbooks.
FIXTURE_RUNBOOKS = [
    {
        "title": "Runbook: Customer ID Type Mismatch",
        "text": (
            "Symptom: contract validation reports TypeMismatch_customer_id -- "
            "customer_id arrives as a non-string type (e.g. a nested array or "
            "number) instead of the expected string identifier. Common root "
            "cause: a schema regression in a recent checkout-service deploy, "
            "often introduced when a client library serializes a composite "
            "object instead of a plain ID. Recommended first step: check the "
            "last checkout-service deployment timestamp against when the "
            "violations started, and roll back if they line up. Do not "
            "silently coerce the type downstream -- fix at the source."
        ),
    },
    {
        "title": "Runbook: Revenue Distribution Drift",
        "text": (
            "Symptom: the Statistical Drift Engine reports a rising PSI and a "
            "significant two-sample KS test result (low p-value) on the "
            "'revenue' field, without any contract violations alongside it -- "
            "the data is well-formed, just distributionally different from "
            "baseline. Common causes: a pricing experiment or promotional "
            "campaign changed the mix of transaction sizes, a currency or "
            "locale misconfiguration inflated or deflated reported amounts, "
            "or an upstream catalogue price update. Recommended first step: "
            "check recent pricing/catalogue deploys and marketing campaign "
            "calendars before treating this as a data quality bug -- a "
            "gradual, sustained shift (not a single spike) usually means the "
            "underlying business reality changed, not the pipeline."
        ),
    },
    {
        "title": "Runbook: ClickHouse Sink Backpressure",
        "text": (
            "Symptom: metrics ingestion lag grows even though upstream "
            "consumers report normal processing rates -- the gap is in the "
            "write path, not the read path. Check the sink's flush interval "
            "and batch size against ClickHouse's actual INSERT latency; a "
            "flush interval shorter than the typical INSERT round trip "
            "causes buffer growth under sustained load. Recommended first "
            "step: check ClickHouse server CPU/memory headroom before "
            "tuning application-side batching."
        ),
    },
]


def main():
    print(f"Loading embedding model '{EMBEDDING_MODEL_NAME}'...")
    model = SentenceTransformer(EMBEDDING_MODEL_NAME)

    client = QdrantClient(host=QDRANT_HOST, port=6333)

    print(f"Creating collection '{QDRANT_COLLECTION}'...")
    if client.collection_exists(QDRANT_COLLECTION):
        client.delete_collection(QDRANT_COLLECTION)
    client.create_collection(
        collection_name=QDRANT_COLLECTION,
        vectors_config=VectorParams(size=EMBEDDING_DIM, distance=Distance.COSINE),
    )

    documents = list(FIXTURE_RUNBOOKS)
    contract_doc = _load_contract_document()
    if contract_doc:
        documents.append(contract_doc)

    points = []
    for i, doc in enumerate(documents):
        vector = model.encode(doc["text"]).tolist()
        points.append(PointStruct(id=i, vector=vector, payload=doc))

    client.upsert(collection_name=QDRANT_COLLECTION, points=points)
    print(f"Seeded {len(points)} document(s) into '{QDRANT_COLLECTION}' "
          f"({len(FIXTURE_RUNBOOKS)} fixture runbook(s)"
          f"{' + 1 data contract' if contract_doc else ', no contract found'}).")


if __name__ == "__main__":
    main()
