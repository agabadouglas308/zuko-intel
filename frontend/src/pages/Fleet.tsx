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

// ---------------------------------------------------------------------------
// Swarm policy event feed
// ---------------------------------------------------------------------------

const KIND_STYLES: Record<string, string> = {
  promote_leader:       'bg-emerald-900/60 text-emerald-300',
  relay_position:       'bg-amber-900/60 text-amber-300',
  hold_position:        'bg-red-900/60 text-red-300',
  vehicle_handoff:      'bg-cyan-900/60 text-cyan-300',
  reallocation_executed:'bg-purple-900/60 text-purple-300',
  fleet_deconfliction:  'bg-slate-700 text-slate-300',
  effector_fired:       'bg-rose-900/60 text-rose-300',
}

const KIND_LABEL: Record<string, string> = {
  promote_leader:       'LEADER HANDOFF',
  relay_position:       'RELAY DISPATCH',
  hold_position:        'EFFECTOR FREEZE',
  vehicle_handoff:      'VEHICLE HANDOFF',
  reallocation_executed:'REALLOCATION',
  fleet_deconfliction:  'DECONFLICTION',
  effector_fired:       'EFFECTOR FIRED',
}

interface FleetEvent {
  id: string
  fleet_id: string
  ts: number
  kind: string
  vehicle_id: string
  reason: string
  details: Record<string, any>
  actor: string
}

function timeAgo(ts: number): string {
  const s = Math.floor(Date.now() / 1000 - ts)
  if (s < 60) return `${s}s ago`
  if (s < 3600) return `${Math.floor(s / 60)}m ago`
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`
  return `${Math.floor(s / 86400)}d ago`
}

function describe(ev: FleetEvent): string {
  switch (ev.kind) {
    case 'promote_leader':
      return `Promoted ${ev.vehicle_id} to fleet leader`
    case 'relay_position':
      return `Dispatched ${ev.vehicle_id} as relay for ${ev.details.for_vehicle || 'lost member'}`
    case 'hold_position':
      return `Freeze: ${ev.vehicle_id} held in place (${ev.details.effector_id || 'effector'})`
    case 'vehicle_handoff':
      return `${ev.details.from_vehicle || '?'} → ${ev.vehicle_id} handoff`
    default:
      return `${ev.kind} on ${ev.vehicle_id}`
  }
}

function SwarmPolicyFeed({
  fleetId,
  onRefresh,
}: {
  fleetId: string | null
  onRefresh: () => void
}) {
  const [events, setEvents] = useState<FleetEvent[]>([])
  const [error, setError] = useState('')

  const fetchEvents = () => {
    if (!fleetId) return
    axios.get(`/fleet/${fleetId}/events?limit=30`)
      .then(r => { setEvents(r.data.items || []); setError('') })
      .catch(e => setError(e?.response?.data?.detail || 'Failed to load events'))
  }

  useEffect(() => {
    fetchEvents()
    const id = setInterval(fetchEvents, 3000)
    return () => clearInterval(id)
  }, [fleetId])

  const simulate = async (kind: string) => {
    if (!fleetId) return
    try {
      await axios.post(`/fleet/${fleetId}/simulate`, { kind })
      fetchEvents()
      onRefresh()
    } catch (e: any) {
      setError(e?.response?.data?.detail || 'Simulate failed')
    }
  }

  return (
    <div className="bg-slate-800 rounded p-4">
      <div className="flex items-center justify-between mb-3">
        <div className="text-xs uppercase tracking-wide text-slate-500">
          Swarm Policy Events ({events.length})
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => simulate('promote_leader')}
            disabled={!fleetId}
            className="text-xs px-2 py-1 rounded bg-emerald-900/40 hover:bg-emerald-800/60 disabled:opacity-40 text-emerald-300 transition"
          >
            Demo: Leader Handoff
          </button>
          <button
            onClick={() => simulate('relay_position')}
            disabled={!fleetId}
            className="text-xs px-2 py-1 rounded bg-amber-900/40 hover:bg-amber-800/60 disabled:opacity-40 text-amber-300 transition"
          >
            Demo: Relay
          </button>
          <button
            onClick={() => simulate('hold_position')}
            disabled={!fleetId}
            className="text-xs px-2 py-1 rounded bg-red-900/40 hover:bg-red-800/60 disabled:opacity-40 text-red-300 transition"
          >
            Demo: Freeze
          </button>
        </div>
      </div>

      {error && (
        <div className="text-xs text-red-400 mb-2">{error}</div>
      )}

      {events.length === 0 ? (
        <div className="text-sm text-slate-500 py-4 text-center">
          No swarm policy activity yet.
          <div className="text-xs text-slate-600 mt-1">
            Use the Demo buttons above to inject a synthetic event, or run a
            scenario that triggers a real one.
          </div>
        </div>
      ) : (
        <ul className="space-y-2 max-h-72 overflow-auto">
          {events.map(ev => (
            <li key={ev.id} className="flex items-start gap-3 py-1 border-b border-slate-700/50 last:border-0">
              <span className={`px-2 py-0.5 rounded text-xs font-medium shrink-0 mt-0.5 ${KIND_STYLES[ev.kind] || 'bg-slate-700 text-slate-300'}`}>
                {KIND_LABEL[ev.kind] || ev.kind.toUpperCase()}
              </span>
              <div className="flex-1 min-w-0">
                <div className="text-sm text-slate-300 truncate">{describe(ev)}</div>
                <div className="text-xs text-slate-500 truncate">
                  {ev.reason} · <span className="text-slate-600">{timeAgo(ev.ts)}</span>
                  {ev.actor !== 'swarm_policy' && (
                    <span className="text-slate-600"> · {ev.actor}</span>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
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

          <div className="lg:col-span-3 flex flex-col gap-4">
            <div className="bg-slate-800 rounded p-4">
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

            <SwarmPolicyFeed fleetId={selected} onRefresh={fetchFleets} />
          </div>
        </div>
      )}
    </div>
  )
}
