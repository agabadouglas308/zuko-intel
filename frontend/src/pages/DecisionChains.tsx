import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import axios from '../api'

interface ChainSummary {
  decision_id: string
  mission_id: string | null
  perception_event_id: string | null
  first_node_at: string | null
  last_node_at: string | null
  node_count: number
  final_outcome: string | null
}

export default function DecisionChains() {
  const [chains, setChains] = useState<ChainSummary[]>([])
  const [pagination, setPagination] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const fetch = (offset = 0) => {
    axios.get(`/decision-audit/chains?limit=50&offset=${offset}`)
      .then(r => {
        const items = Array.isArray(r.data?.items) ? r.data.items : []
        setChains(items)
        setPagination(r.data?.pagination || null)
        setError('')
      })
      .catch(e => {
        setChains([])
        setError(e?.response?.data?.detail || 'Could not load chains')
      })
      .finally(() => setLoading(false))
  }

  useEffect(() => { fetch(0) }, [])

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-3xl font-bold text-emerald-400">Decision Audit</h1>
          <div className="text-slate-400 text-sm mt-1">
            Every consequential action, with its full reasoning chain.
          </div>
        </div>
        {pagination && (
          <div className="text-right text-xs text-slate-500">
            <div>{pagination.total} chains</div>
          </div>
        )}
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-slate-400">Loading…</div>
      ) : chains.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">
          No decision chains yet. Trigger a reactive proposal to see one appear.
        </div>
      ) : (
        <div className="bg-slate-800 rounded overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                <th className="text-left px-4 py-3 font-medium">Decision</th>
                <th className="text-left px-4 py-3 font-medium">Mission</th>
                <th className="text-left px-4 py-3 font-medium">Started</th>
                <th className="text-left px-4 py-3 font-medium">Nodes</th>
                <th className="text-left px-4 py-3 font-medium">Outcome</th>
                <th className="text-right px-4 py-3 font-medium"></th>
              </tr>
            </thead>
            <tbody>
              {chains.map(c => (
                <tr key={c.decision_id} className="border-t border-slate-700 hover:bg-slate-750/50">
                  <td className="px-4 py-3 font-mono text-xs text-emerald-400">
                    {c.decision_id.slice(0, 8)}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-400">
                    {c.mission_id ? c.mission_id.slice(0, 8) : '—'}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">
                    {c.first_node_at ? new Date(c.first_node_at).toLocaleString() : '—'}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-300">
                    {c.node_count}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-300 truncate max-w-xs">
                    {c.final_outcome || <span className="text-amber-400">in progress</span>}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/decision-audit/${c.decision_id}`}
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
