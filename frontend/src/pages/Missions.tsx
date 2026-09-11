import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axios from '../api'

interface Mission {
  id: string
  name: string
  state: string
  mission_type: string
  created_at: string | null
}

const STATE_STYLES: Record<string, string> = {
  draft: 'bg-slate-700 text-slate-300',
  planning: 'bg-blue-900/50 text-blue-300',
  awaiting_approval: 'bg-amber-900/50 text-amber-300',
  approved: 'bg-cyan-900/50 text-cyan-300',
  executing: 'bg-emerald-900/50 text-emerald-300 animate-pulse',
  paused: 'bg-yellow-900/50 text-yellow-300',
  completed: 'bg-emerald-800/50 text-emerald-200',
  failed: 'bg-red-900/50 text-red-300',
  aborted: 'bg-red-900/30 text-red-400',
}

export default function Missions() {
  const [missions, setMissions] = useState<Mission[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const fetchMissions = () => {
    axios.get('/missions')
      .then(r => { setMissions(r.data); setError('') })
      .catch(e => setError(e?.response?.data?.detail || 'Failed to load missions'))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    fetchMissions()
    const id = setInterval(fetchMissions, 3000)
    return () => clearInterval(id)
  }, [])

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-3xl font-bold text-emerald-400">Missions</h1>
        <Link
          to="/missions/new"
          className="bg-emerald-600 hover:bg-emerald-500 px-4 py-2 rounded text-sm font-medium transition"
        >
          + New Mission
        </Link>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-slate-400">Loading missions…</div>
      ) : missions.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">
          No missions yet. Click "New Mission" to create one.
        </div>
      ) : (
        <div className="bg-slate-800 rounded overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                <th className="text-left px-4 py-3 font-medium">Name</th>
                <th className="text-left px-4 py-3 font-medium">Type</th>
                <th className="text-left px-4 py-3 font-medium">State</th>
                <th className="text-left px-4 py-3 font-medium">Created</th>
                <th className="text-right px-4 py-3 font-medium"></th>
              </tr>
            </thead>
            <tbody>
              {missions.map(m => (
                <tr key={m.id} className="border-t border-slate-700 hover:bg-slate-750/50">
                  <td className="px-4 py-3 font-medium">{m.name}</td>
                  <td className="px-4 py-3 text-slate-400">{m.mission_type}</td>
                  <td className="px-4 py-3">
                    <span className={`px-2 py-1 rounded text-xs font-medium ${STATE_STYLES[m.state] || 'bg-slate-700'}`}>
                      {m.state}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-slate-500 text-xs">
                    {m.created_at ? new Date(m.created_at).toLocaleString() : '-'}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/missions/${m.id}`}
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
