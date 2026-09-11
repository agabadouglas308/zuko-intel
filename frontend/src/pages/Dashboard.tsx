import { useEffect, useState } from 'react'
import axios from '../api'
import { useAuth } from '../auth'

export default function Dashboard() {
  const { user } = useAuth()
  const [health, setHealth] = useState<any>(null)

  useEffect(() => {
    axios.get('/health').then(r => setHealth(r.data)).catch(() => {})
  }, [])

  return (
    <div className="space-y-6">
      <h1 className="text-3xl font-bold text-emerald-400">Dashboard</h1>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-slate-800 p-4 rounded">
          <div className="text-slate-400 text-sm">Signed in as</div>
          <div className="text-lg font-medium">{user?.username}</div>
          <div className="text-xs text-slate-500 mt-1">role: {user?.role}</div>
        </div>
        <div className="bg-slate-800 p-4 rounded">
          <div className="text-slate-400 text-sm">Backend status</div>
          <div className={`text-lg font-medium ${health?.status === 'ok' ? 'text-emerald-400' : 'text-red-400'}`}>
            {health?.status ?? 'unknown'}
          </div>
          <div className="text-xs text-slate-500 mt-1">DB: {health?.database ?? '?'}</div>
        </div>
        <div className="bg-slate-800 p-4 rounded">
          <div className="text-slate-400 text-sm">Version</div>
          <div className="text-lg font-medium">{health?.version ?? '-'}</div>
        </div>
      </div>
    </div>
  )
}
