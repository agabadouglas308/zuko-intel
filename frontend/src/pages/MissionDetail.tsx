import { useEffect, useRef, useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import axios from '../api'

interface MissionTask {
  task_type: string
  order_index: number
  parameters: any
  depends_on: string[]
  id: string
}

interface Mission {
  id: string
  name: string
  state: string
  mission_type: string
  objective: string
  plan: MissionTask[]
  constraints: any
  assigned_vehicles: string[]
  created_by: string
  approved_by: string | null
  created_at: string | null
  started_at: string | null
  completed_at: string | null
  error_message: string | null
}

interface MissionEvent {
  timestamp: string
  event_type: string
  actor: string
  details: any
}

const STATE_STYLES: Record<string, string> = {
  awaiting_approval: 'bg-amber-900/50 text-amber-300',
  approved: 'bg-cyan-900/50 text-cyan-300',
  executing: 'bg-emerald-900/50 text-emerald-300 animate-pulse',
  paused: 'bg-yellow-900/50 text-yellow-300',
  completed: 'bg-emerald-800/50 text-emerald-200',
  failed: 'bg-red-900/50 text-red-300',
  aborted: 'bg-red-900/30 text-red-400',
}

export default function MissionDetail() {
  const { id } = useParams<{ id: string }>()
  const [mission, setMission] = useState<Mission | null>(null)
  const [events, setEvents] = useState<MissionEvent[]>([])
  const [allocation, setAllocation] = useState<any>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [wsConnected, setWsConnected] = useState(false)
  const eventsEndRef = useRef<HTMLDivElement>(null)
  const wsRef = useRef<WebSocket | null>(null)

  const fetchMission = () => {
    if (!id) return
    axios.get(`/missions/${id}`)
      .then(r => { setMission(r.data); setError('') })
      .catch(e => setError(e?.response?.data?.detail || 'Mission not found'))
    axios.get(`/missions/${id}/allocation`)
      .then(r => setAllocation(r.data))
      .catch(() => {})
  }

  // Poll only the mission body (small payload)
  useEffect(() => {
    fetchMission()
    const interval = setInterval(fetchMission, 3000)
    return () => clearInterval(interval)
  }, [id])

  // WebSocket for live events
  useEffect(() => {
    if (!id) return
    const token = localStorage.getItem('token')
    if (!token) return

    // Build the WebSocket URL through the Vite proxy
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'

    let retries = 0
    const maxRetries = 5

    const connect = async () => {
      let ticket = ''
      try {
        const r = await axios.post('/auth/ws-ticket')
        ticket = r.data.ticket
      } catch {
        return
      }
      const wsUrl = `${proto}://${window.location.host}/missions/${id}/ws?ticket=${encodeURIComponent(ticket)}`
      const ws = new WebSocket(wsUrl)
      wsRef.current = ws

      ws.onopen = () => {
        setWsConnected(true)
        retries = 0
      }

      ws.onmessage = (msg) => {
        try {
          const evt: MissionEvent = JSON.parse(msg.data)
          setEvents(prev => {
            // Avoid duplicates by timestamp + type
            const key = `${evt.timestamp}|${evt.event_type}`
            const exists = prev.some(e => `${e.timestamp}|${e.event_type}` === key)
            if (exists) return prev
            return [...prev, evt]
          })

          // Terminal events: refetch mission body once to update state
          if (['mission_completed', 'mission_failed', 'mission_aborted'].includes(evt.event_type)) {
            fetchMission()
          }
        } catch {
          // ignore malformed
        }
      }

      ws.onclose = () => {
        setWsConnected(false)
        // Try to reconnect if not terminal
        if (retries < maxRetries) {
          retries += 1
          setTimeout(connect, 2000 * retries)
        }
      }

      ws.onerror = () => {
        // onclose will fire next
      }
    }

    connect()

    return () => {
      if (wsRef.current) {
        wsRef.current.onclose = null
        wsRef.current.close()
      }
    }
  }, [id])

  // Auto-scroll events
  useEffect(() => {
    if (eventsEndRef.current) {
      eventsEndRef.current.scrollIntoView({ behavior: 'smooth' })
    }
  }, [events.length])

  const action = async (path: string, label: string) => {
    if (!id) return
    setBusy(true)
    setError('')
    try {
      if (path === 'execute') {
        await axios.post(`/missions/${id}/execute`)
      } else {
        await axios.post(`/missions/${id}/${path}`)
      }
      fetchMission()
    } catch (e: any) {
      // PCS and vehicle-lock failures return a structured detail object;
      // render it as text instead of passing an object to React.
      const detail = e?.response?.data?.detail
      setError(
        typeof detail === 'string'
          ? detail
          : detail
            ? JSON.stringify(detail)
            : `${label} failed`,
      )
    } finally {
      setBusy(false)
    }
  }

  if (error && !mission) {
    return <div className="bg-red-900/40 text-red-300 p-4 rounded">{error}</div>
  }

  if (!mission) {
    return <div className="text-slate-400">Loading…</div>
  }

  const canApprove = mission.state === 'awaiting_approval'
  const canExecute = mission.state === 'approved'
  const canPause = mission.state === 'executing'
  const canResume = mission.state === 'paused'
  const canAbort = ['executing', 'paused', 'approved'].includes(mission.state)

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <Link to="/missions" className="text-slate-500 hover:text-slate-300 text-sm">← Missions</Link>
          <h1 className="text-3xl font-bold text-emerald-400 mt-1">{mission.name}</h1>
          <div className="text-slate-400 text-sm mt-1">{mission.objective}</div>
        </div>
        <div className="flex flex-col items-end gap-2">
          <span className={`px-3 py-1 rounded text-sm font-medium ${STATE_STYLES[mission.state] || 'bg-slate-700'}`}>
            {mission.state}
          </span>
          <Link
            to={`/missions/${mission.id}/debrief`}
            className="text-xs text-emerald-400 hover:text-emerald-300"
          >
            View debrief →
          </Link>
          <div className="flex items-center gap-1 text-xs">
            <span className={`w-2 h-2 rounded-full ${wsConnected ? 'bg-emerald-400 animate-pulse' : 'bg-slate-600'}`} />
            <span className="text-slate-500">
              {wsConnected ? 'live' : 'disconnected'}
            </span>
          </div>
        </div>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      <div className="flex gap-2">
        {canApprove && (
          <button
            onClick={() => action('approve', 'Approve')} disabled={busy}
            className="bg-amber-600 hover:bg-amber-500 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium transition"
          >
            Approve
          </button>
        )}
        {canExecute && (
          <button
            onClick={() => action('execute', 'Execute')} disabled={busy}
            className="bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium transition"
          >
            Execute
          </button>
        )}
        {canPause && (
          <button
            onClick={() => action('pause', 'Pause')} disabled={busy}
            className="bg-yellow-600 hover:bg-yellow-500 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium transition"
          >
            Pause
          </button>
        )}
        {canResume && (
          <button
            onClick={() => action('resume', 'Resume')} disabled={busy}
            className="bg-cyan-600 hover:bg-cyan-500 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium transition"
          >
            Resume
          </button>
        )}
        {canAbort && (
          <button
            onClick={() => action('abort', 'Abort')} disabled={busy}
            className="bg-red-700 hover:bg-red-600 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium transition"
          >
            Abort
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <InfoCard label="Type" value={mission.mission_type} />
        <InfoCard label="Created by" value={mission.created_by} />
        <InfoCard label="Approved by" value={mission.approved_by || '—'} />
        <InfoCard label="Vehicles" value={mission.assigned_vehicles.join(', ')} />
      </div>

      {allocation && Object.keys(allocation.groups || {}).length > 0 && (
        <div className="bg-slate-800 rounded p-4">
          <h2 className="text-lg font-medium text-emerald-400 mb-3">Fleet allocation</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {Object.entries(allocation.groups).map(([vid, tasks]: [string, any]) => (
              <div key={vid} className="bg-slate-900 rounded p-3">
                <div className="font-mono text-sm text-emerald-400 mb-2">{vid}</div>
                <div className="space-y-1">
                  {tasks.map((t: any) => (
                    <div key={t.task_id} className="flex items-center gap-2 text-xs">
                      <span className="text-slate-500 w-6">{t.order_index}</span>
                      <span className="text-slate-300">{t.task_type}</span>
                      <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] ${
                        t.state === 'completed' ? 'bg-emerald-900/50 text-emerald-300' :
                        t.state === 'running' ? 'bg-cyan-900/50 text-cyan-300' :
                        t.state === 'failed' ? 'bg-red-900/50 text-red-300' :
                        'bg-slate-800 text-slate-500'
                      }`}>{t.state}</span>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
          {allocation.reassignments && allocation.reassignments.length > 0 && (
            <div className="mt-3 pt-3 border-t border-slate-700">
              <div className="text-xs text-amber-400 mb-1">Reassignments</div>
              {allocation.reassignments.map((r: any, i: number) => (
                <div key={i} className="text-xs text-slate-400 font-mono">
                  {(r.timestamp || '').slice(11, 19)} — {JSON.stringify(r.details).slice(0, 100)}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-slate-800 rounded p-4">
          <h2 className="text-lg font-medium text-emerald-400 mb-3">Plan ({mission.plan.length} tasks)</h2>
          <div className="space-y-1 max-h-96 overflow-auto">
            {mission.plan.map((task, i) => (
              <div key={task.id} className="flex items-start gap-3 text-sm bg-slate-900 p-2 rounded">
                <div className="text-slate-500 w-6 text-right">{i}</div>
                <div className="flex-1">
                  <div className="font-medium text-slate-200">{task.task_type}</div>
                  <div className="text-xs text-slate-500 font-mono">
                    {JSON.stringify(task.parameters)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-slate-800 rounded p-4">
          <h2 className="text-lg font-medium text-emerald-400 mb-3">
            Live Events ({events.length})
          </h2>
          <div className="space-y-1 max-h-96 overflow-auto font-mono text-xs">
            {events.length === 0 ? (
              <div className="text-slate-500">Waiting for events…</div>
            ) : (
              events.map((e, i) => (
                <div key={i} className="flex gap-2 bg-slate-900 p-2 rounded">
                  <span className="text-slate-500 whitespace-nowrap">
                    {(e.timestamp || '').slice(11, 19)}
                  </span>
                  <span className={`whitespace-nowrap ${eventColor(e.event_type)}`}>
                    {e.event_type}
                  </span>
                  {e.details?.vehicle_id && (
                    <span className="text-slate-500">[{e.details.vehicle_id}]</span>
                  )}
                </div>
              ))
            )}
            <div ref={eventsEndRef} />
          </div>
        </div>
      </div>

      {mission.error_message && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          <strong>Error:</strong> {mission.error_message}
        </div>
      )}
    </div>
  )
}

function InfoCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-slate-800 p-3 rounded">
      <div className="text-slate-500 text-xs">{label}</div>
      <div className="text-sm text-slate-200 truncate">{value}</div>
    </div>
  )
}

function eventColor(type: string): string {
  if (type.includes('fail')) return 'text-red-400'
  if (type.includes('complete')) return 'text-emerald-400'
  if (type.includes('violation')) return 'text-amber-400'
  if (type.includes('task')) return 'text-cyan-400'
  if (type.includes('advice')) return 'text-purple-400'
  return 'text-slate-400'
}
