import { useEffect, useMemo, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import axios from '../api'

interface Track {
  id: string
  object_class: string
  status: string
  threat_level: string
  threat_score: number
  lat: number | null
  lng: number | null
  alt_msl: number | null
  confidence: number
  update_count: number
  sensor_ids: string[]
  rank_score: number
  rank_reasons: string[]
  last_seen: number
  decision_id: string | null
}

const STATUS_COLORS: Record<string, string> = {
  new:         '#38bdf8',
  tracking:    '#34d399',
  lost:        '#94a3b8',
  engaged:     '#fb923c',
  resolved:    '#22c55e',
  dismissed:   '#64748b',
}

const THREAT_RANK: Record<string, number> = {
  hostile:    4,
  suspicious: 3,
  unknown:    2,
  benign:     1,
}

function ThreatMap() {
  const mapRef = useRef<L.Map | null>(null)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const markersRef = useRef<Record<string, L.Marker>>({})
  const [tracks, setTracks] = useState<Track[]>([])
  const [selected, setSelected] = useState<Track | null>(null)
  const [error, setError] = useState('')
  const [autoCentre, setAutoCentre] = useState(true)

  const fetchTracks = () => {
    axios.get('/tracks?limit=200')
      .then(r => { setTracks(r.data.items || []); setError('') })
      .catch(e => setError(e?.response?.data?.detail || 'Failed to load tracks'))
  }

  // Init map once
  useEffect(() => {
    if (mapRef.current || !containerRef.current) return
    const map = L.map(containerRef.current, {
      center: [51.5074, -0.1278],
      zoom: 14,
      zoomControl: true,
    })
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; CARTO &copy; OpenStreetMap',
      subdomains: ['a', 'b', 'c', 'd'],
      maxZoom: 19,
    }).addTo(map)
    mapRef.current = map
  }, [])

  // Poll tracks
  useEffect(() => {
    fetchTracks()
    const id = setInterval(fetchTracks, 3000)
    return () => clearInterval(id)
  }, [])

  // Sync markers with tracks
  useEffect(() => {
    const map = mapRef.current
    if (!map) return

    const seen = new Set<string>()

    for (const t of tracks) {
      if (t.lat == null || t.lng == null) continue
      seen.add(t.id)

      const color = STATUS_COLORS[t.status] || '#94a3b8'
      const isHostile = t.threat_level === 'hostile'
      const isSelected = selected?.id === t.id

      const size = isSelected ? 22 : (isHostile ? 18 : 14)
      const ring = isSelected ? '3px solid #fff' : `2px solid #0f172a`
      const glow = isHostile ? `0 0 12px ${color}, 0 0 4px ${color}` : `0 0 6px ${color}`

      const icon = L.divIcon({
        className: '',
        html: `<div style="width:${size}px;height:${size}px;border-radius:50%;background:${color};border:${ring};box-shadow:${glow};"></div>`,
        iconSize: [size, size],
        iconAnchor: [size / 2, size / 2],
      })

      const existing = markersRef.current[t.id]
      if (existing) {
        existing.setLatLng([t.lat, t.lng])
        existing.setIcon(icon)
      } else {
        const m = L.marker([t.lat, t.lng], { icon })
        m.on('click', () => setSelected(t))
        m.addTo(map)
        markersRef.current[t.id] = m
      }
    }

    // Remove markers for tracks that disappeared
    for (const id of Object.keys(markersRef.current)) {
      if (!seen.has(id)) {
        markersRef.current[id].remove()
        delete markersRef.current[id]
      }
    }

    // Auto-centre on the highest-ranked track
    if (autoCentre && tracks.length > 0) {
      const top = [...tracks].sort((a, b) => b.rank_score - a.rank_score)[0]
      if (top.lat != null && top.lng != null) {
        map.setView([top.lat, top.lng], map.getZoom(), { animate: true })
      }
      setAutoCentre(false)  // one-shot
    }
  }, [tracks, selected, autoCentre])

  const sorted = useMemo(() => {
    return [...tracks].sort((a, b) => b.rank_score - a.rank_score)
  }, [tracks])

  return (
    <div className="h-[calc(100vh-4rem)] flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <h1 className="text-3xl font-bold text-emerald-400">Live Threat Map</h1>
        <div className="text-xs text-slate-500">
          {tracks.length} active tracks · auto-refresh 3s ·{' '}
          <button
            onClick={() => setAutoCentre(true)}
            className="text-emerald-400 hover:text-emerald-300 underline"
          >
            recentre on top threat
          </button>
        </div>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      <div className="flex-1 flex gap-3 min-h-0">
        {/* Ranked list */}
        <aside className="w-80 flex flex-col gap-2 overflow-auto">
          <div className="text-xs uppercase tracking-wide text-slate-500 mb-1">
            Ranked Tracks
          </div>
          {sorted.length === 0 ? (
            <div className="bg-slate-800 rounded p-4 text-sm text-slate-500 text-center">
              No active tracks. Feed the pipeline to create some.
            </div>
          ) : (
            sorted.map((t, i) => (
              <button
                key={t.id}
                onClick={() => {
                  setSelected(t)
                  if (t.lat != null && t.lng != null && mapRef.current) {
                    mapRef.current.setView([t.lat, t.lng], 15, { animate: true })
                  }
                }}
                className={`text-left bg-slate-800 rounded p-3 transition border ${
                  selected?.id === t.id
                    ? 'border-emerald-500'
                    : 'border-transparent hover:border-slate-700'
                }`}
              >
                <div className="flex items-center justify-between mb-1">
                  <span className="text-xs text-slate-500">#{i + 1}</span>
                  <span
                    className="px-2 py-0.5 rounded text-xs font-medium"
                    style={{
                      background: `${STATUS_COLORS[t.status]}20`,
                      color: STATUS_COLORS[t.status],
                    }}
                  >
                    {t.status}
                  </span>
                </div>
                <div className="font-medium text-slate-200 truncate">
                  {t.object_class}
                </div>
                <div className="text-xs text-slate-500 mt-1">
                  {t.threat_level} · score {t.rank_score.toFixed(2)} · {t.update_count} updates
                </div>
                {t.rank_reasons.length > 0 && (
                  <ul className="text-xs text-slate-500 mt-1 space-y-0.5">
                    {t.rank_reasons.slice(0, 2).map((r, idx) => (
                      <li key={idx}>· {r}</li>
                    ))}
                  </ul>
                )}
              </button>
            ))
          )}
        </aside>

        {/* Map */}
        <div className="flex-1 rounded overflow-hidden border border-slate-800 relative">
          <div ref={containerRef} style={{ width: '100%', height: '100%' }} />

          {selected && (
            <div className="absolute top-3 right-3 w-72 bg-slate-900/95 backdrop-blur rounded p-3 border border-slate-700 text-sm">
              <div className="flex items-start justify-between mb-2">
                <div>
                  <div className="text-xs uppercase text-slate-500">Selected</div>
                  <div className="font-medium text-slate-200">{selected.object_class}</div>
                </div>
                <button
                  onClick={() => setSelected(null)}
                  className="text-slate-500 hover:text-slate-300 text-xs"
                >
                  ✕
                </button>
              </div>
              <div className="space-y-1 text-xs">
                <Row label="ID" value={selected.id.slice(0, 8)} />
                <Row label="Status" value={selected.status} />
                <Row label="Threat" value={`${selected.threat_level} (${selected.threat_score.toFixed(2)})`} />
                <Row label="Rank" value={selected.rank_score.toFixed(3)} />
                <Row label="Updates" value={String(selected.update_count)} />
                <Row label="Sensors" value={selected.sensor_ids.join(', ')} />
                {selected.lat != null && (
                  <Row label="Position" value={`${selected.lat.toFixed(5)}, ${selected.lng!.toFixed(5)}`} />
                )}
              </div>
              {selected.decision_id && (
                <a
                  href={`/decision-audit/${selected.decision_id}`}
                  className="block mt-2 text-xs text-emerald-400 hover:text-emerald-300"
                >
                  View decision chain →
                </a>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-2">
      <span className="text-slate-500">{label}</span>
      <span className="text-slate-300 truncate">{value}</span>
    </div>
  )
}

export default ThreatMap
