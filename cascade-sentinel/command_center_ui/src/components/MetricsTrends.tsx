import { useEffect, useState, useCallback } from 'react'
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts'
import { fetchMetricsTrends } from '../api'

interface ChartPoint {
  bucket: string
  avg_latency_ms: number
  invalid_count: number
  total_count: number
}

export default function MetricsTrends() {
  const [points, setPoints] = useState<ChartPoint[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    fetchMetricsTrends()
      .then((data) => {
        const mapped = data.validation_trends.map((row) => ({
          bucket: String(row.bucket),
          avg_latency_ms: Number(row.avg_latency_ms),
          invalid_count: Number(row.invalid_count),
          total_count: Number(row.total_count),
        }))
        setPoints(mapped)
      })
      .catch((e) => setError(String(e)))
  }, [])

  useEffect(() => {
    load()
    const interval = setInterval(load, 10000)
    return () => clearInterval(interval)
  }, [load])

  return (
    <div>
      <h2>Validation Latency Trend</h2>
      {error && <p style={{ color: '#ef4444' }}>Error: {error}</p>}
      {points.length === 0 && !error && <p style={{ color: '#9ca3af' }}>No data yet.</p>}
      {points.length > 0 && (
        <ResponsiveContainer width="100%" height={240}>
          <LineChart data={points}>
            <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
            <XAxis dataKey="bucket" tick={{ fontSize: 10, fill: '#9ca3af' }} />
            <YAxis tick={{ fontSize: 10, fill: '#9ca3af' }} />
            <Tooltip contentStyle={{ background: '#1f2937', border: 'none', fontSize: 12 }} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Line type="monotone" dataKey="avg_latency_ms" stroke="#60a5fa" name="avg latency (ms)" />
            <Line type="monotone" dataKey="invalid_count" stroke="#f87171" name="invalid records" />
          </LineChart>
        </ResponsiveContainer>
      )}
    </div>
  )
}
