import { useEffect, useState } from 'react'
import axios from '../api'

interface FleetMember {
  vehicle_id: string
  role: string
  metadata: Record<string, any>
}

interface Fleet {
  id: string
  name: string
  members: FleetMember[]
  parent_fleet_id: string | null
}

interface MemberTelemetry {
  vehicle_id: string
  role: string
  telemetry: {
    status: string
    battery: number
    position: { x: number; y: number; z: number }
    global?: { lat: number; lng: number; alt_msl: number }
  } | null
}

const ROLE_STYLES: Record<string, string> = {
  leader:   'bg-emerald-900/50 text-emerald-300',
  follower: 'bg-blue-900/50 text-blue-300',
  sensor:   'bg-cyan-900/50 text-cyan-300',
  relay:    'bg-amber-900/50 text-amber-300',
  effector: 'bg-red-900/50 text-red-300',
}

export default function Fleet() {
  const [fleets, setFleets] = useState<Fleet[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [members, setMembers] = useState<MemberTelemetry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const fetchFleets = () => {
    axios.get('/fleet/list')
      .then(r => {
        const list: Fleet[] = r.data.fleets || []
        setFleets(list)
        if (!selected && list.length > 0) setSelected(list[0].id)
        setError('')
      })
      .catch(e => setError(e?.response?.data?.detail || 'Failed to load fleets'))
      .finally(() => setLoading(false))
  }

  const fetchMembers = () => {
    if (!selected) return
    axios.get(`/fleet/${selected}/members`)
      .then(r => setMembers(r.data.members || []))
      .catch(e => setError(e?.response?.data?.detail || 'Failed to load members'))
  }

  useEffect(() => {
    fetchFleets()
    const id = setInterval(fetchFleets, 5000)
    return () => clearInterval(id)
  }, [])

  useEffect(() => {
    fetchMembers()
    const id = setInterval(fetchMembers, 2000)
    return () => clearInterval(id)
  }, [selected])

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-3xl font-bold text-emerald-400">Fleet</h1>
        <div className="text-xs text-slate-500">Auto-refresh every 5s</div>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-slate-400">Loading fleets…</div>
      ) : fleets.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">
          No fleets registered. Run a scenario:<br />
          <code className="text-emerald-400">python scripts/run_scenario.py patrol</code>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
          <aside className="bg-slate-800 rounded p-3">
            <div className="text-xs uppercase tracking-wide text-slate-500 mb-2">
              Fleets ({fleets.length})
            </div>
            <ul className="space-y-1">
              {fleets.map(f => (
                <li key={f.id}>
                  <button
                    onClick={() => setSelected(f.id)}
                    className={`w-full text-left px-3 py-2 rounded text-sm transition ${
                      selected === f.id
                        ? 'bg-emerald-900/50 text-emerald-300'
                        : 'text-slate-300 hover:bg-slate-700'
                    }`}
                  >
                    <div className="font-medium">{f.name}</div>
                    <div className="text-xs text-slate-500">{f.members.length} members</div>
                  </button>
                </li>
              ))}
            </ul>
          </aside>

          <div className="lg:col-span-3 bg-slate-800 rounded p-4">
            <div className="text-xs uppercase tracking-wide text-slate-500 mb-3">
              Members
            </div>
            <table className="w-full text-sm">
              <thead className="text-slate-400">
                <tr>
                  <th className="text-left px-3 py-2 font-medium">Vehicle</th>
                  <th className="text-left px-3 py-2 font-medium">Role</th>
                  <th className="text-left px-3 py-2 font-medium">Status</th>
                  <th className="text-right px-3 py-2 font-medium">Battery</th>
                  <th className="text-right px-3 py-2 font-medium">Position</th>
                </tr>
              </thead>
              <tbody>
                {members.map(m => (
                  <tr key={m.vehicle_id} className="border-t border-slate-700">
                    <td className="px-3 py-2 font-mono text-xs">{m.vehicle_id}</td>
                    <td className="px-3 py-2">
                      <span className={`px-2 py-0.5 rounded text-xs font-medium ${ROLE_STYLES[m.role] || 'bg-slate-700'}`}>
                        {m.role}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-slate-400">{m.telemetry?.status || '—'}</td>
                    <td className="px-3 py-2 text-right text-slate-400">
                      {m.telemetry ? `${m.telemetry.battery.toFixed(0)}%` : '—'}
                    </td>
                    <td className="px-3 py-2 text-right text-slate-500 text-xs font-mono">
                      {m.telemetry
                        ? `(${m.telemetry.position.x.toFixed(0)}, ${m.telemetry.position.y.toFixed(0)}, ${m.telemetry.position.z.toFixed(0)})`
                        : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
