import { useEffect, useRef, useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import axios from '../api'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

interface ReplayEvent {
  timestamp: string | null
  event_type: string
  actor: string
  details: any
}

interface TrackPoint {
  timestamp: string | null
  lat: number | null
  lng: number | null
  x: number | null
  y: number | null
  z: number | null
  battery: number | null
  status: string | null
  vehicle_id: string | null
}

interface ReplaySummary {
  duration_s: number
  distance_m: number
  max_altitude_m: number | null
  min_battery_pct: number | null
  sample_count: number
  task_count: number
  completed_tasks: number
  final_state: string
  event_count: number
}

interface ReplayData {
  mission: {
    id: string
    name: string
    state: string
    mission_type: string
    objective: string
    assigned_vehicles: string[]
    created_at: string | null
    started_at: string | null
    completed_at: string | null
    error_message: string | null
  }
  events: ReplayEvent[]
  track: TrackPoint[]
  summary: ReplaySummary
}

const SPEEDS = [1, 2, 4, 8, 16]

export default function MissionDebrief() {
  const { id } = useParams<{ id: string }>()
  const [data, setData] = useState<ReplayData | null>(null)
  const [error, setError] = useState('')
  const [currentIndex, setCurrentIndex] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(4)

  const mapRef = useRef<L.Map | null>(null)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const polylineRef = useRef<L.Polyline | null>(null)
  const markerRef = useRef<L.CircleMarker | L.Marker | null>(null)
  const startMarkerRef = useRef<L.CircleMarker | null>(null)
  const endMarkerRef = useRef<L.CircleMarker | null>(null)
  const timelineRef = useRef<HTMLDivElement | null>(null)

  // Fetch replay data
  useEffect(() => {
    if (!id) return
    axios.get(`/missions/${id}/replay`)
      .then(r => {
        setData(r.data)
        setCurrentIndex(0)
      })
      .catch(e => setError(e?.response?.data?.detail || 'Replay not available'))
  }, [id])

  // Playback loop
  useEffect(() => {
    if (!playing || !data) return
    const events = data.events
    if (currentIndex >= events.length - 1) {
      setPlaying(false)
      return
    }
    // Advance one event at a rate proportional to speed
    const interval = Math.max(40, 300 / speed)
    const t = setTimeout(() => setCurrentIndex(i => Math.min(i + 1, events.length - 1)), interval)
    return () => clearTimeout(t)
  }, [playing, currentIndex, data, speed])

  // Init map
  useEffect(() => {
    if (!data || !containerRef.current || mapRef.current) return
    const track = data.track.filter(p => p.lat != null && p.lng != null)
    const center: [number, number] = track.length
      ? [track[0].lat as number, track[0].lng as number]
      : [51.5074, -0.1278]

    const map = L.map(containerRef.current, {
      center,
      zoom: 15,
    })
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; OpenStreetMap &copy; CARTO',
      maxZoom: 19,
      subdomains: 'abcd',
    }).addTo(map)

    // Full path polyline (light grey — shows where the mission went)
    if (track.length > 1) {
      const latlngs = track.map(p => [p.lat as number, p.lng as number]) as [number, number][]
      polylineRef.current = L.polyline(latlngs, {
        color: '#64748b',
        weight: 2,
        opacity: 0.5,
        dashArray: '4,4',
      }).addTo(map)

      // Start marker
      startMarkerRef.current = L.circleMarker(latlngs[0], {
        radius: 6, color: '#10b981', fillColor: '#10b981', fillOpacity: 1,
      }).bindPopup('Start').addTo(map)

      // End marker
      endMarkerRef.current = L.circleMarker(latlngs[latlngs.length - 1], {
        radius: 6, color: '#ef4444', fillColor: '#ef4444', fillOpacity: 1,
      }).bindPopup('End').addTo(map)

      // Vehicle marker (will be positioned each frame)
      markerRef.current = L.circleMarker(latlngs[0], {
        radius: 8, color: '#22d3ee', fillColor: '#22d3ee', fillOpacity: 1,
        weight: 2,
      }).addTo(map)
    }

    mapRef.current = map
    setTimeout(() => map.invalidateSize(), 200)
    return () => {
      map.remove()
      mapRef.current = null
      polylineRef.current = null
      markerRef.current = null
      startMarkerRef.current = null
      endMarkerRef.current = null
    }
  }, [data])

  // Compute the "state" at currentIndex
  const currentEventTs = data?.events[currentIndex]?.timestamp
  const currentEventTime = currentEventTs ? new Date(currentEventTs).getTime() : 0

  // Latest track point at or before the current event time
  const currentTrack = (() => {
    if (!data) return null
    let best: TrackPoint | null = null
    for (const t of data.track) {
      if (!t.timestamp) continue
      const tt = new Date(t.timestamp).getTime()
      if (tt <= currentEventTime) best = t
      else break
    }
    if (!best && data.track.length) best = data.track[0]
    return best
  })()

  // Update marker position
  useEffect(() => {
    if (!mapRef.current || !markerRef.current || !currentTrack) return
    if (currentTrack.lat == null || currentTrack.lng == null) return
    const pos: [number, number] = [currentTrack.lat, currentTrack.lng]
    markerRef.current.setLatLng(pos)

    const popup = `
      <div style="font-size:12px">
        <div><b>t+${currentEventTs ? (new Date(currentEventTs).getTime() - new Date(data!.events[0].timestamp!).getTime()) / 1000 : 0}s</b></div>
        <div>alt AGL: ${currentTrack.z?.toFixed(1) ?? '?'} m</div>
        <div>battery: ${currentTrack.battery?.toFixed(1) ?? '?'}%</div>
        <div>status: ${currentTrack.status ?? '?'}</div>
      </div>`
    markerRef.current.bindPopup(popup)
  }, [currentTrack, currentEventTs])

  // Auto-scroll the timeline to the current event
  useEffect(() => {
    if (!timelineRef.current) return
    const active = timelineRef.current.querySelector('[data-active="true"]') as HTMLElement | null
    if (active) active.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [currentIndex])

  if (error) {
    return (
      <div className="space-y-4">
        <Link to="/missions" className="text-slate-500 hover:text-slate-300 text-sm">← Missions</Link>
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">{error}</div>
      </div>
    )
  }

  if (!data) {
    return <div className="text-slate-400">Loading replay…</div>
  }

  const s = data.summary
  const durationStr = `${Math.floor(s.duration_s / 60)}m ${Math.floor(s.duration_s % 60)}s`
  const distanceStr = s.distance_m > 1000 ? `${(s.distance_m / 1000).toFixed(2)} km` : `${s.distance_m.toFixed(0)} m`

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-start justify-between">
        <div>
          <Link to={`/missions/${data.mission.id}`} className="text-slate-500 hover:text-slate-300 text-sm">← Mission detail</Link>
          <h1 className="text-2xl font-bold text-emerald-400 mt-1">
            Debrief: {data.mission.name}
          </h1>
          <div className="text-slate-400 text-sm">{data.mission.objective}</div>
        </div>
        <span className={`px-3 py-1 rounded text-sm font-medium ${
          s.final_state === 'completed' ? 'bg-emerald-800/50 text-emerald-200' :
          s.final_state === 'failed' ? 'bg-red-900/50 text-red-300' :
          'bg-slate-700 text-slate-300'
        }`}>{s.final_state}</span>
      </div>

      {/* Summary cards */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <SummaryCard label="Duration" value={durationStr} />
        <SummaryCard label="Distance" value={distanceStr} />
        <SummaryCard label="Max alt" value={s.max_altitude_m != null ? `${s.max_altitude_m.toFixed(1)} m` : '—'} />
        <SummaryCard label="Min battery" value={s.min_battery_pct != null ? `${s.min_battery_pct.toFixed(1)}%` : '—'} />
        <SummaryCard label="Tasks" value={`${s.completed_tasks} / ${s.task_count}`} />
      </div>

      {/* Map + Timeline */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-3">
          <div
            ref={containerRef}
            style={{
              height: '500px',
              width: '100%',
              borderRadius: '0.5rem',
              border: '1px solid #1e293b',
            }}
          />

          {/* Playback controls */}
          <div className="bg-slate-800 rounded p-3 flex items-center gap-3 flex-wrap">
            <button
              onClick={() => setPlaying(p => !p)}
              className="bg-emerald-600 hover:bg-emerald-500 px-4 py-1.5 rounded text-sm font-medium"
            >
              {playing ? 'Pause' : 'Play'}
            </button>
            <button
              onClick={() => { setCurrentIndex(0); setPlaying(false) }}
              className="bg-slate-700 hover:bg-slate-600 px-3 py-1.5 rounded text-sm"
            >
              Rewind
            </button>
            <button
              onClick={() => { setCurrentIndex(data.events.length - 1); setPlaying(false) }}
              className="bg-slate-700 hover:bg-slate-600 px-3 py-1.5 rounded text-sm"
            >
              End
            </button>

            <span className="text-slate-400 text-xs ml-2">Speed</span>
            <div className="flex gap-1">
              {SPEEDS.map(sp => (
                <button
                  key={sp}
                  onClick={() => setSpeed(sp)}
                  className={`px-2 py-1 rounded text-xs font-mono ${
                    speed === sp ? 'bg-emerald-700 text-white' : 'bg-slate-700 text-slate-300 hover:bg-slate-600'
                  }`}
                >
                  {sp}×
                </button>
              ))}
            </div>

            <span className="text-slate-400 text-xs ml-auto font-mono">
              {currentIndex + 1} / {data.events.length}
            </span>
          </div>

          {/* Scrubbing slider */}
          <div className="bg-slate-800 rounded p-3">
            <input
              type="range"
              min={0}
              max={data.events.length - 1}
              value={currentIndex}
              onChange={e => { setCurrentIndex(Number(e.target.value)); setPlaying(false) }}
              className="w-full accent-emerald-500"
            />
            <div className="flex justify-between text-xs text-slate-500 mt-1">
              <span>t+0</span>
              <span>{currentEventTs ? `t+${((new Date(currentEventTs).getTime() - new Date(data.events[0].timestamp!).getTime()) / 1000).toFixed(1)}s` : ''}</span>
              <span>t+{s.duration_s.toFixed(0)}s</span>
            </div>
          </div>
        </div>

        {/* Event timeline */}
        <div className="bg-slate-800 rounded p-3 flex flex-col" style={{ maxHeight: '700px' }}>
          <h2 className="text-sm font-medium text-emerald-400 mb-2">
            Event timeline ({data.events.length})
          </h2>
          <div ref={timelineRef} className="flex-1 overflow-auto font-mono text-xs space-y-0.5">
            {data.events.map((e, i) => {
              const active = i === currentIndex
              return (
                <div
                  key={i}
                  data-active={active ? 'true' : 'false'}
                  onClick={() => { setCurrentIndex(i); setPlaying(false) }}
                  className={`flex gap-2 p-1.5 rounded cursor-pointer ${
                    active ? 'bg-emerald-900/60 border border-emerald-700' : 'hover:bg-slate-700/50'
                  }`}
                >
                  <span className="text-slate-500 whitespace-nowrap">
                    {e.timestamp ? new Date(e.timestamp).toISOString().slice(11, 19) : '--:--:--'}
                  </span>
                  <span className={`whitespace-nowrap ${eventColor(e.event_type)}`}>
                    {e.event_type}
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {data.mission.error_message && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          <strong>Error:</strong> {data.mission.error_message}
        </div>
      )}
    </div>
  )
}

function SummaryCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-slate-800 p-3 rounded">
      <div className="text-slate-500 text-xs">{label}</div>
      <div className="text-lg text-slate-100 font-medium truncate">{value}</div>
    </div>
  )
}

function eventColor(type: string): string {
  if (type.includes('fail')) return 'text-red-400'
  if (type.includes('complete')) return 'text-emerald-400'
  if (type.includes('violation')) return 'text-amber-400'
  if (type.includes('failsafe')) return 'text-red-400 font-bold'
  if (type.includes('task')) return 'text-cyan-400'
  if (type.includes('advice') || type.includes('policy')) return 'text-purple-400'
  if (type.includes('approval')) return 'text-amber-300'
  if (type.includes('sample')) return 'text-slate-400'
  return 'text-slate-300'
}
