import { useEffect, useRef, useState } from 'react'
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
  decision_id: string | null
}

const STATUS_COLORS: Record<string, string> = {
  new:      '#38bdf8',
  tracking: '#34d399',
  lost:     '#f59e0b',
  engaged:  '#fb923c',
  resolved: '#22c55e',
  dismissed:'#64748b',
}

export default function ThreatMap() {
  const divRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const markersRef = useRef<Record<string, L.Marker>>({})

  const [tracks, setTracks] = useState<Track[]>([])
  const [selected, setSelected] = useState<Track | null>(null)
  const [error, setError] = useState('')
  const [mapReady, setMapReady] = useState(false)
  const [lastFetch, setLastFetch] = useState('never')

  // ---- map init (runs once) ----
  useEffect(() => {
    if (!divRef.current || mapRef.current) return
    const map = L.map(divRef.current, {
      center: [51.5074, -0.1278],
      zoom: 14,
    })
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; CARTO &copy; OpenStreetMap',
      subdomains: ['a', 'b', 'c', 'd'],
    }).addTo(map)
    mapRef.current = map
    setMapReady(true)
  }, [])

  // ---- fetch (no filters, no query params — simplest possible call) ----
  useEffect(() => {
    let cancelled = false

    const doFetch = async () => {
      try {
        const r = await axios.get('/tracks')
        if (cancelled) return
        const items: Track[] = r.data?.items ?? []
        console.log(`[ThreatMap] got ${items.length} tracks`)
        setTracks(items)
        setError('')
        setLastFetch(new Date().toLocaleTimeString())
      } catch (e: any) {
        if (cancelled) return
        console.error('[ThreatMap] fetch failed', e)
        setError(e?.message || 'fetch failed')
        setLastFetch('error')
      }
    }

    doFetch()
    const id = setInterval(doFetch, 3000)
    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [])

  // ---- markers ----
  useEffect(() => {
    const map = mapRef.current
    if (!map || !mapReady) return

    console.log(`[ThreatMap] rendering ${tracks.length} markers`)
    const seen = new Set<string>()

    for (const t of tracks) {
      if (t.lat == null || t.lng == null) {
        console.log(`[ThreatMap] skip ${t.id.slice(0, 8)} (no lat/lng)`)
        continue
      }
      seen.add(t.id)
      const color = STATUS_COLORS[t.status] || '#94a3b8'
      const icon = L.divIcon({
        className: '',
        html: `<div style="width:16px;height:16px;border-radius:50%;background:${color};border:2px solid #0f172a;box-shadow:0 0 8px ${color};"></div>`,
        iconSize: [16, 16],
        iconAnchor: [8, 8],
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
        console.log(`[ThreatMap] + marker ${t.id.slice(0, 8)} at ${t.lat}, ${t.lng}`)
      }
    }

    for (const id of Object.keys(markersRef.current)) {
      if (!seen.has(id)) {
        markersRef.current[id].remove()
        delete markersRef.current[id]
      }
    }
  }, [tracks, mapReady])

  return (
    <div className="h-[calc(100vh-4rem)] flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <h1 className="text-3xl font-bold text-emerald-400">Live Threat Map</h1>
        <div className="text-xs text-slate-500">
          {tracks.length} tracks · last fetch {lastFetch}
        </div>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      <div className="flex-1 flex gap-3 min-h-0">
        <aside className="w-80 overflow-auto space-y-2">
          <div className="text-xs uppercase tracking-wide text-slate-500">
            Tracks ({tracks.length})
          </div>
          {tracks.length === 0 && (
            <div className="bg-slate-800 rounded p-4 text-sm text-slate-500 text-center">
              No tracks. Run the pipeline.
            </div>
          )}
          {tracks.map(t => (
            <button
              key={t.id}
              onClick={() => {
                setSelected(t)
                if (t.lat != null && t.lng != null) {
                  mapRef.current?.setView([t.lat, t.lng], 15)
                }
              }}
              className="w-full text-left bg-slate-800 rounded p-3 hover:bg-slate-750"
            >
              <div className="flex justify-between text-xs mb-1">
                <span className="text-slate-500">{t.id.slice(0, 8)}</span>
                <span style={{ color: STATUS_COLORS[t.status] || '#94a3b8' }}>
                  {t.status}
                </span>
              </div>
              <div className="text-slate-200 text-sm">{t.object_class}</div>
              <div className="text-xs text-slate-500">
                rank {t.rank_score.toFixed(2)} · {t.update_count} updates
              </div>
            </button>
          ))}
        </aside>

        <div className="flex-1 rounded overflow-hidden border border-slate-800 relative">
          <div ref={divRef} style={{ width: '100%', height: '100%' }} />
          {selected && (
            <div className="absolute top-3 right-3 w-72 bg-slate-900/95 rounded p-3 border border-slate-700 text-xs z-[1000]">
              <div className="flex justify-between mb-2">
                <span className="text-slate-200 font-medium">
                  {selected.object_class}
                </span>
                <button onClick={() => setSelected(null)} className="text-slate-500">
                  ✕
                </button>
              </div>
              <div className="space-y-1">
                <div className="flex justify-between">
                  <span className="text-slate-500">Status</span>
                  <span style={{ color: STATUS_COLORS[selected.status] }}>
                    {selected.status}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Threat</span>
                  <span className="text-slate-300">
                    {selected.threat_level} ({selected.threat_score.toFixed(2)})
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Rank</span>
                  <span className="text-slate-300">{selected.rank_score.toFixed(3)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Position</span>
                  <span className="text-slate-300">
                    {selected.lat?.toFixed(5)}, {selected.lng?.toFixed(5)}
                  </span>
                </div>
              </div>
              {selected.rank_reasons.length > 0 && (
                <ul className="mt-2 space-y-0.5 text-slate-500">
                  {selected.rank_reasons.map((r, i) => (
                    <li key={i}>· {r}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
