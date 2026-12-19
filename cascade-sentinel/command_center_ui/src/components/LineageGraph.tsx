import { useEffect, useState, useCallback } from 'react'
import ReactFlow, { Background, Controls, type Node, type Edge, MarkerType } from 'reactflow'
import { fetchLineageIncidents, type LineageIncident } from '../api'

// The 5-node topology is fixed application structure, mirroring
// worker/lineage.py's build_poc_lineage() -- not incident data, so it's
// not fetched from an endpoint (same as a frontend knowing how to lay
// out a fixed org chart while "who's affected right now" comes from the
// API below).
const TOPOLOGY_NODES = [
  { id: 'checkout_service', x: 0, y: 80 },
  { id: 'redpanda_topic_transactions', x: 260, y: 80 },
  { id: 'cascade_sentinel_worker', x: 520, y: 80 },
  { id: 'clickhouse_analytics_vault', x: 780, y: 80 },
  { id: 'executive_revenue_dashboard', x: 1040, y: 80 },
]

const TOPOLOGY_EDGES: Array<[string, string]> = [
  ['checkout_service', 'redpanda_topic_transactions'],
  ['redpanda_topic_transactions', 'cascade_sentinel_worker'],
  ['cascade_sentinel_worker', 'clickhouse_analytics_vault'],
  ['clickhouse_analytics_vault', 'executive_revenue_dashboard'],
]

export default function LineageGraph() {
  const [incidents, setIncidents] = useState<LineageIncident[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    fetchLineageIncidents()
      .then((data) => setIncidents(data.incidents))
      .catch((e) => setError(String(e)))
  }, [])

  useEffect(() => {
    load()
    const interval = setInterval(load, 10000)
    return () => clearInterval(interval)
  }, [load])

  const latest = incidents[0]
  const affected = new Set<string>()
  if (latest) {
    affected.add(latest.faulty_node)
    for (const n of latest.blast_radius_nodes) affected.add(n)
  }

  const nodes: Node[] = TOPOLOGY_NODES.map((n) => ({
    id: n.id,
    position: { x: n.x, y: n.y },
    data: { label: n.id },
    style: {
      background: affected.has(n.id) ? '#7f1d1d' : '#1f2937',
      color: '#f9fafb',
      border: affected.has(n.id) ? '2px solid #ef4444' : '1px solid #4b5563',
      borderRadius: 8,
      padding: 10,
      fontSize: 11,
      width: 210,
    },
  }))

  const edges: Edge[] = TOPOLOGY_EDGES.map(([source, target]) => ({
    id: `${source}-${target}`,
    source,
    target,
    animated: affected.has(source) && affected.has(target),
    markerEnd: { type: MarkerType.ArrowClosed },
    style: { stroke: affected.has(source) && affected.has(target) ? '#ef4444' : '#6b7280' },
  }))

  return (
    <div>
      <h2>Lineage Graph</h2>
      {error && <p style={{ color: '#ef4444' }}>Error: {error}</p>}
      <p style={{ fontSize: 13, color: '#9ca3af' }}>
        {incidents.length} incident(s) on record.
        {latest && ` Highlighted: nodes affected by the most recent incident (${latest.incident_id.slice(0, 8)}).`}
      </p>
      <div style={{ height: 260, background: '#111827', borderRadius: 8 }}>
        <ReactFlow nodes={nodes} edges={edges} fitView proOptions={{ hideAttribution: true }}>
          <Background color="#374151" />
          <Controls />
        </ReactFlow>
      </div>
    </div>
  )
}
