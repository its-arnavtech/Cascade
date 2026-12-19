// API client for the Command Center. Defaults to same-origin '/api',
// which nginx reverse-proxies to command-center-api-gateway in-cluster
// (see nginx.conf) -- avoids CORS entirely in the deployed build.
// Override with VITE_API_BASE_URL for local `npm run dev` against a
// port-forwarded gateway (e.g. http://localhost:8090).
const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api'

export interface LineageIncident {
  incident_id: string
  pipeline_id: string
  faulty_node: string
  blast_radius_nodes: string[]
  trace_latency_ms: number
  detected_at: string
}

export interface Recommendation {
  incident_id: string
  pipeline_id: string
  root_cause_summary: string
  recommended_action: string
  confidence: number
  requires_approval: number
  created_at: string
  approved_by: string | null
  approved_at: string | null
}

export interface MetricsTrends {
  validation_trends: Array<Record<string, unknown>>
  drift_trends: Array<Record<string, unknown>>
}

async function getJSON<T>(path: string): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`)
  if (!res.ok) throw new Error(`${path} failed: ${res.status}`)
  return res.json()
}

export function fetchLineageIncidents(): Promise<{ incidents: LineageIncident[] }> {
  return getJSON('/lineage/incidents')
}

export function fetchRecommendations(): Promise<{ recommendations: Recommendation[] }> {
  return getJSON('/recommendations')
}

export function fetchMetricsTrends(): Promise<MetricsTrends> {
  return getJSON('/metrics/trends')
}

export async function approveRecommendation(incidentId: string, approvedBy: string): Promise<void> {
  const res = await fetch(`${API_BASE}/recommendations/${encodeURIComponent(incidentId)}/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approved_by: approvedBy }),
  })
  if (!res.ok) throw new Error(`approve failed: ${res.status}`)
}
