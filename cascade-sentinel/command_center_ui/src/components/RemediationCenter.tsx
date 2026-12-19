import { useEffect, useState, useCallback } from 'react'
import { fetchRecommendations, approveRecommendation, type Recommendation } from '../api'

export default function RemediationCenter() {
  const [recs, setRecs] = useState<Recommendation[]>([])
  const [error, setError] = useState<string | null>(null)
  const [approving, setApproving] = useState<string | null>(null)

  const load = useCallback(() => {
    fetchRecommendations()
      .then((data) => setRecs(data.recommendations))
      .catch((e) => setError(String(e)))
  }, [])

  useEffect(() => {
    load()
    const interval = setInterval(load, 10000)
    return () => clearInterval(interval)
  }, [load])

  async function handleApprove(incidentId: string) {
    setApproving(incidentId)
    try {
      await approveRecommendation(incidentId, 'command-center-operator')
      await load()
    } catch (e) {
      setError(String(e))
    } finally {
      setApproving(null)
    }
  }

  return (
    <div>
      <h2>Remediation Resolution Center</h2>
      {error && <p style={{ color: '#ef4444' }}>Error: {error}</p>}
      {recs.length === 0 && !error && <p style={{ color: '#9ca3af' }}>No recommendations yet.</p>}
      {recs.length > 0 && (
        <table style={{ fontSize: 13, borderCollapse: 'collapse' }}>
          <thead>
            <tr style={{ textAlign: 'left', color: '#9ca3af' }}>
              <th>Incident</th>
              <th>Root Cause</th>
              <th>Recommended Action</th>
              <th>Confidence</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {recs.map((r) => (
              <tr key={r.incident_id} style={{ borderTop: '1px solid #374151' }}>
                <td style={{ fontFamily: 'monospace', fontSize: 11 }}>{r.incident_id.slice(0, 8)}</td>
                <td>{r.root_cause_summary}</td>
                <td>{r.recommended_action}</td>
                <td>{(Number(r.confidence) * 100).toFixed(0)}%</td>
                <td>
                  {r.approved_by ? (
                    <span style={{ color: '#34d399' }}>Approved by {r.approved_by}</span>
                  ) : (
                    <button disabled={approving === r.incident_id} onClick={() => handleApprove(r.incident_id)}>
                      {approving === r.incident_id ? 'Approving...' : 'Approve'}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
