import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import axios from '../api'
import { useAuth } from '../auth'

interface PolicySummary {
  id: string
  name: string
  display_name: string
  description: string | null
  active: boolean
  current_version: number
  created_by: string | null
  created_at: string | null
  updated_at: string | null
}

export default function PoliciesList() {
  const { user } = useAuth()
  const nav = useNavigate()
  const [policies, setPolicies] = useState<PolicySummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const canEdit = user?.role === 'admin'

  useEffect(() => {
    axios.get('/policy/list')
      .then(r => {
        const items = Array.isArray(r.data?.policies) ? r.data.policies : []
        setPolicies(items)
        setError('')
      })
      .catch(e => setError(e?.response?.data?.detail || 'Could not load policies'))
      .finally(() => setLoading(false))
  }, [])

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <h1 className="text-3xl font-bold text-emerald-400">Policies</h1>
          <div className="text-slate-400 text-sm mt-1">
            Digital Rules of Engagement — versioned and auditable.
          </div>
        </div>
        {canEdit && (
          <button
            onClick={() => nav('/policies/new')}
            className="bg-emerald-600 hover:bg-emerald-500 px-4 py-2 rounded text-sm font-medium transition"
          >
            + New Policy
          </button>
        )}
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-slate-400">Loading…</div>
      ) : policies.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">
          No policies found. The built-in templates should have been seeded at startup.
        </div>
      ) : (
        <div className="bg-slate-800 rounded overflow-hidden">
          <table className="w-full text-sm">
            <thead className="bg-slate-900 text-slate-400">
              <tr>
                <th className="text-left px-4 py-3 font-medium">Name</th>
                <th className="text-left px-4 py-3 font-medium">Display</th>
                <th className="text-left px-4 py-3 font-medium">Version</th>
                <th className="text-left px-4 py-3 font-medium">Status</th>
                <th className="text-right px-4 py-3 font-medium"></th>
              </tr>
            </thead>
            <tbody>
              {policies.map(p => (
                <tr key={p.id} className="border-t border-slate-700 hover:bg-slate-750/50">
                  <td className="px-4 py-3 font-mono text-xs text-emerald-400">
                    {p.name}
                  </td>
                  <td className="px-4 py-3 text-slate-200">{p.display_name}</td>
                  <td className="px-4 py-3 text-slate-400 text-xs">v{p.current_version}</td>
                  <td className="px-4 py-3">
                    <span className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                      p.active
                        ? 'bg-emerald-900/60 text-emerald-300'
                        : 'bg-slate-700 text-slate-400'
                    }`}>
                      {p.active ? 'active' : 'inactive'}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">
                    <Link
                      to={`/policies/${p.name}`}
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
