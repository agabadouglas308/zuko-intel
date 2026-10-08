import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axios from '../api'

interface Event {
  id: string
  timestamp: string
  sensor_id: string
  sensor_type: string
  object_class: string
  confidence: number
  status: string
  threat_level: string | null
  threat_score: number | null
  mission_id: string | null
}

interface ListResp {
  items: Event[]
  pagination: { total: number; limit: number; offset: number; has_more: boolean }
}

const THREAT_STYLES: Record<string, string> = {
  benign: 'bg-slate-700 text-slate-300',
  unknown: 'bg-blue-900/50 text-blue-300',
  suspicious: 'bg-amber-900/50 text-amber-300',
  hostile: 'bg-red-900/50 text-red-300 animate-pulse',
}

const STATUS_STYLES: Record<string, string> = {
  new: 'bg-blue-900/50 text-blue-300',
  tracking: 'bg-cyan-900/50 text-cyan-300',
  escalated: 'bg-red-900/50 text-red-300',
  lost: 'bg-slate-700 text-slate-400',
  resolved: 'bg-emerald-900/50 text-emerald-300',
  dismissed: 'bg-slate-700 text-slate-500',
}

export default function Perception() {
  const [events, setEvents] = useState<Event[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [threatFilter, setThreatFilter] = useState('')
  const [sinceMinutes, setSinceMinutes] = useState('60')
  const [sensorFilter, setSensorFilter] = useState('')

  const fetchEvents = () => {
    const params = new URLSearchParams()
    if (threatFilter) params.set('threat_level', threatFilter)
    if (sensorFilter) params.set('sensor_id', sensorFilter)
    if (sinceMinutes) params.set('since_minutes', sinceMinutes)
    params.set('limit', '100')

    axios.get<ListResp>(`/perception/events?${params.toString()}`)
      .then(r => { setEvents(r.data.items); setError('') })
      .catch(e => setError(e?.response?.data?.detail || 'Failed to load events'))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    fetchEvents()
    const id = setInterval(fetchEvents, 5000)
    return () => clearInterval(id)
  }, [threatFilter, sensorFilter, sinceMinutes])

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-3xl font-bold text-emerald-400">Perception</h1>
        <div className="text-xs text-slate-500">Auto-refresh every 5s</div>
      </div>

      <div className="bg-slate-800 rounded p-4 flex flex-wrap gap-4 items-end">
        <div>
          <label className="block text-xs text-slate-400 mb-1">Threat</label>
          <select
            value={threatFilter}
            onChange={e => setThreatFilter(e.target.value)}
            className="bg-slate-900 border border-slate-700 text-slate-200 rounded px-3 py-1.5 text-sm"
          >
            <option value="">All</option>
            <option value="benign">Benign</option>
            <option value="unknown">Unknown</option>
            <option value="suspicious">Suspicious</option>
            <option value="hostile">Hostile</option>
          </select>
        </div>
        <div>
          <label className="block text-xs text-slate-400 mb-1">Sensor</label>
          <input
            value={sensorFilter}
            onChange={e => setSensorFilter(e.target.value)}
            placeholder="cam-01"
            className="bg-slate-900 border border-slate-700 text-slate-200 rounded px-3 py-1.5 text-sm w-40"
          />
        </div>
        <div>
          <label className="block text-xs text-slate-400 mb-1">Since (min)</label>
          <input
            value={sinceMinutes}
            onChange={e => setSinceMinutes(e.target.value)}
            className="bg-slate-900 border border-slate-700 text-slate-200 rounded px-3 py-1.5 text-sm w-24"
          />
        </div>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-slate-400">Loading events…</div>
      ) : events.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">
          No events match these filters.
        </div>
      ) : (
        <div className="bg-slate-800 rounded overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                <th className="text-left px-4 py-3 font-medium">Time</th>
                <th className="text-left px-4 py-3 font-medium">Sensor</th>
                <th className="text-left px-4 py-3 font-medium">Class</th>
                <th className="text-right px-4 py-3 font-medium">Conf</th>
                <th className="text-left px-4 py-3 font-medium">Threat</th>
                <th className="text-left px-4 py-3 font-medium">Status</th>
                <th className="text-right px-4 py-3 font-medium"></th>
              </tr>
            </thead>
            <tbody>
              {events.map(e => (
                <tr key={e.id} className="border-t border-slate-700 hover:bg-slate-750/50">
                  <td className="px-4 py-3 text-slate-500 text-xs">
                    {new Date(e.timestamp).toLocaleTimeString()}
                  </td>
                  <td className="px-4 py-3 text-slate-300">{e.sensor_id}</td>
                  <td className="px-4 py-3 text-slate-400">{e.object_class}</td>
                  <td className="px-4 py-3 text-right text-slate-400">
                    {(e.confidence * 100).toFixed(0)}%
                  </td>
                  <td className="px-4 py-3">
                    <span className={`px-2 py-1 rounded text-xs font-medium ${THREAT_STYLES[e.threat_level || 'unknown'] || 'bg-slate-700'}`}>
                      {e.threat_level || 'unknown'}
                      {e.threat_score != null && ` ${e.threat_score.toFixed(2)}`}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <span className={`px-2 py-1 rounded text-xs ${STATUS_STYLES[e.status] || 'bg-slate-700'}`}>
                      {e.status}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/perception/${e.id}`}
                      className="text-emerald-400 hover:text-emerald-300 text-xs"
                    >
                      View →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
