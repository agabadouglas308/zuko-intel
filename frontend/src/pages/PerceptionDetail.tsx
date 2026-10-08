import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import axios from '../api'

interface Position {
  local_x: number | null
  local_y: number | null
  local_z: number | null
  lat: number | null
  lng: number | null
  alt_msl: number | null
}

interface Motion {
  heading_deg: number | null
  speed_mps: number | null
}

interface Event {
  id: string
  timestamp: string
  sensor_id: string
  sensor_type: string
  object_class: string
  confidence: number
  position: Position
  motion: Motion
  status: string
  threat_level: string | null
  threat_score: number | null
  details: Record<string, any>
  mission_id: string | null
  vehicle_id: string | null
  created_by: string | null
}

interface ProposeResult {
  event_id: string
  proposal: {
    tier: number
    tier_name: string
    authority: string
    reasons: string[]
    standing_authorized: boolean
  }
  mission: {
    id: string
    name: string
    state: string
    mission_type: string
    task_count: number
  } | null
}

const THREAT_STYLES: Record<string, string> = {
  benign: 'bg-slate-700 text-slate-300',
  unknown: 'bg-blue-900/50 text-blue-300',
  suspicious: 'bg-amber-900/50 text-amber-300',
  hostile: 'bg-red-900/50 text-red-300',
}

export default function PerceptionDetail() {
  const { id } = useParams<{ id: string }>()
  const [event, setEvent] = useState<Event | null>(null)
  const [vehicles, setVehicles] = useState<string[]>([])
  const [vehicle, setVehicle] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [proposing, setProposing] = useState(false)
  const [proposeResult, setProposeResult] = useState<ProposeResult | null>(null)

  useEffect(() => {
    if (!id) return
    Promise.all([
      axios.get<Event>(`/perception/events/${id}`),
      axios.get<{ vehicles: string[] }>('/sim/vehicles'),
    ])
      .then(([ev, vs]) => {
        setEvent(ev.data)
        setVehicles(vs.data.vehicles)
        if (vs.data.vehicles.length > 0) setVehicle(vs.data.vehicles[0])
      })
      .catch(e => setError(e?.response?.data?.detail || 'Failed to load event'))
      .finally(() => setLoading(false))
  }, [id])

  const propose = async () => {
    if (!event || !vehicle) return
    setProposing(true)
    setError('')
    try {
      const storedContext = (event.details?.assessment_context as Record<string, any>) || {}
      const r = await axios.post<ProposeResult>('/reactive/propose', {
        event_id: event.id,
        policy_name: 'critical_infrastructure',
        context: storedContext,
        default_vehicle_id: vehicle,
      })
      setProposeResult(r.data)
    } catch (e: any) {
      setError(e?.response?.data?.detail || 'Propose failed')
    } finally {
      setProposing(false)
    }
  }

  if (loading) return <div className="text-slate-400">Loading event…</div>
  if (!event) return <div className="text-red-300">{error || 'Event not found'}</div>

  const reasons: string[] = (event.details?.threat_reasons as string[]) || []
  const ctx = (event.details?.assessment_context as Record<string, any>) || {}

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <div>
          <Link to="/perception" className="text-xs text-slate-500 hover:text-slate-300">
            ← Perception
          </Link>
          <h1 className="text-3xl font-bold text-emerald-400 mt-1">
            {event.object_class}
            <span className="text-slate-500 text-xl ml-2 font-normal">@{event.sensor_id}</span>
          </h1>
        </div>
        <span className={`px-3 py-1.5 rounded text-sm font-medium ${THREAT_STYLES[event.threat_level || 'unknown'] || 'bg-slate-700'}`}>
          {event.threat_level || 'unknown'}
          {event.threat_score != null && ` · ${event.threat_score.toFixed(2)}`}
        </span>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card title="Event">
          <Field label="Timestamp" value={new Date(event.timestamp).toLocaleString()} />
          <Field label="Sensor type" value={event.sensor_type} />
          <Field label="Confidence" value={`${(event.confidence * 100).toFixed(0)}%`} />
          <Field label="Status" value={event.status} />
          <Field label="Created by" value={event.created_by || '—'} />
        </Card>

        <Card title="Position">
          <Field label="Local NED" value={`(${fmt(event.position.local_x)}, ${fmt(event.position.local_y)}, ${fmt(event.position.local_z)})`} />
          <Field label="Lat / Lng" value={`${fmt(event.position.lat)} / ${fmt(event.position.lng)}`} />
          <Field label="Alt MSL" value={fmt(event.position.alt_msl, ' m')} />
          <Field label="Heading" value={fmt(event.motion.heading_deg, '°')} />
          <Field label="Speed" value={fmt(event.motion.speed_mps, ' m/s')} />
        </Card>

        <Card title="Threat reasons">
          {reasons.length === 0 ? (
            <div className="text-slate-500 text-sm">No reasons recorded.</div>
          ) : (
            <ul className="space-y-1.5 text-sm text-slate-300">
              {reasons.map((r, i) => (
                <li key={i} className="flex gap-2">
                  <span className="text-emerald-500">•</span>
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Assessment context">
          {Object.keys(ctx).length === 0 ? (
            <div className="text-slate-500 text-sm">No context stored.</div>
          ) : (
            <div className="space-y-1 text-sm">
              {Object.entries(ctx).map(([k, v]) => (
                <div key={k} className="flex justify-between">
                  <span className="text-slate-500">{k}</span>
                  <span className="text-slate-300">{JSON.stringify(v)}</span>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      <Card title="Response">
        {event.mission_id ? (
          <div className="space-y-2">
            <div className="text-sm text-slate-400">
              A response mission has already been created for this event.
            </div>
            <Link
              to={`/missions/${event.mission_id}`}
              className="text-emerald-400 hover:text-emerald-300 text-sm"
            >
              View mission →
            </Link>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="flex items-end gap-3 flex-wrap">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Vehicle</label>
                <select
                  value={vehicle}
                  onChange={e => setVehicle(e.target.value)}
                  className="bg-slate-900 border border-slate-700 text-slate-200 rounded px-3 py-1.5 text-sm"
                >
                  {vehicles.length === 0 && <option value="">No vehicles</option>}
                  {vehicles.map(v => <option key={v} value={v}>{v}</option>)}
                </select>
              </div>
              <button
                disabled={!vehicle || proposing}
                onClick={propose}
                className="bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 disabled:text-slate-500 px-4 py-2 rounded text-sm font-medium transition"
              >
                {proposing ? 'Proposing…' : 'Propose Response'}
              </button>
            </div>

            {proposeResult && (
              <div className="bg-slate-900 rounded p-4 text-sm space-y-2">
                <div className="text-slate-400">
                  Tier <span className="text-emerald-400">{proposeResult.proposal.tier}</span>
                  {' · '}
                  <span className="text-slate-300">{proposeResult.proposal.tier_name}</span>
                  {' · authority '}
                  <span className="text-slate-300">{proposeResult.proposal.authority}</span>
                </div>
                {proposeResult.mission ? (
                  <div>
                    Mission created:{' '}
                    <Link
                      to={`/missions/${proposeResult.mission.id}`}
                      className="text-emerald-400 hover:text-emerald-300"
                    >
                      {proposeResult.mission.name}
                    </Link>
                    {' '}({proposeResult.mission.state})
                  </div>
                ) : (
                  <div className="text-slate-400">
                    No mission created — proposal tier was below threshold.
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </Card>
    </div>
  )
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="bg-slate-800 rounded p-4">
      <div className="text-xs uppercase tracking-wide text-slate-500 mb-3">{title}</div>
      {children}
    </div>
  )
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between text-sm py-1">
      <span className="text-slate-500">{label}</span>
      <span className="text-slate-300">{value}</span>
    </div>
  )
}

function fmt(v: number | null | undefined, suffix = ''): string {
  if (v == null) return '—'
  return `${v.toFixed(2)}${suffix}`
}
