import LineageGraph from './components/LineageGraph'
import MetricsTrends from './components/MetricsTrends'
import RemediationCenter from './components/RemediationCenter'

export default function App() {
  return (
    <div
      style={{
        background: '#0b0f19',
        color: '#f9fafb',
        minHeight: '100vh',
        padding: 24,
        fontFamily: 'system-ui, sans-serif',
      }}
    >
      <h1>Cascade Command Center</h1>
      <p style={{ color: '#9ca3af' }}>Phase 2 Slice 4 -- live, ClickHouse-backed via the API gateway.</p>
      <div style={{ display: 'grid', gap: 24, marginTop: 24 }}>
        <LineageGraph />
        <MetricsTrends />
        <RemediationCenter />
      </div>
    </div>
  )
}
