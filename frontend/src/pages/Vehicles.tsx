import { useEffect, useRef, useState, FormEvent } from 'react'
import axios from '../api'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import iconUrl from 'leaflet/dist/images/marker-icon.png'
import iconShadow from 'leaflet/dist/images/marker-shadow.png'

const DefaultIcon = L.icon({
  iconUrl,
  shadowUrl: iconShadow,
  iconSize: [25, 41],
  iconAnchor: [12, 41],
})
L.Marker.prototype.options.icon = DefaultIcon

interface Telemetry {
  vehicle_id: string
  position: { x: number; y: number; z: number }
  velocity: { x: number; y: number; z: number }
  heading: number
  battery: number
  status: string
  gps_ok: boolean
  motor_ok: boolean
}

const BASE_LAT = 51.5074
const BASE_LNG = -0.1278
const METERS_PER_DEG_LAT = 111320

function toLatLng(x: number, y: number): [number, number] {
  const lat = BASE_LAT + y / METERS_PER_DEG_LAT
  const lng = BASE_LNG + x / (METERS_PER_DEG_LAT * Math.cos((BASE_LAT * Math.PI) / 180))
  return [lat, lng]
}

export default function Vehicles() {
  const [ids, setIds] = useState<string[]>([])
  const [telemetry, setTelemetry] = useState<Record<string, Telemetry>>({})
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const wsRefs = useRef<Record<string, WebSocket>>({})
  const mapContainerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const markersRef = useRef<Record<string, L.Marker>>({})

  const fetchIds = async () => {
    try {
      const r = await axios.get('/sim/vehicles')
      setIds(r.data.vehicles || [])
    } catch { /* ignore */ }
  }

  useEffect(() => {
    fetchIds()
    const id = setInterval(fetchIds, 3000)
    return () => clearInterval(id)
  }, [])

  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) return

    const map = L.map(mapContainerRef.current, {
      center: [BASE_LAT, BASE_LNG],
      zoom: 17,
    })

    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; OpenStreetMap &copy; CARTO',
      maxZoom: 19,
      subdomains: 'abcd',
    }).addTo(map)

    L.circle([BASE_LAT, BASE_LNG], {
      radius: 500,
      color: '#10b981',
      fillOpacity: 0.05,
      weight: 1,
    }).addTo(map)

    L.marker([BASE_LAT, BASE_LNG]).addTo(map).bindPopup('Home / Origin (0,0)')

    mapRef.current = map
    setTimeout(() => map.invalidateSize(), 200)

    return () => {
      map.remove()
      mapRef.current = null
    }
  }, [])

  useEffect(() => {
    for (const vid of Object.keys(wsRefs.current)) {
      if (!ids.includes(vid)) {
        wsRefs.current[vid].close()
        delete wsRefs.current[vid]
      }
    }

    for (const vid of ids) {
      if (wsRefs.current[vid]) continue
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
      const url = `${proto}://${window.location.host}/sim/vehicles/${vid}/ws`
      const ws = new WebSocket(url)
      ws.onmessage = (msg) => {
        try {
          const data: Telemetry = JSON.parse(msg.data)
          if ((data as any).error) return
          setTelemetry(prev => ({ ...prev, [vid]: data }))
        } catch { /* ignore */ }
      }
      ws.onclose = () => { delete wsRefs.current[vid] }
      wsRefs.current[vid] = ws
    }
  }, [ids])

  useEffect(() => {
    return () => {
      for (const ws of Object.values(wsRefs.current)) ws.close()
    }
  }, [])

  useEffect(() => {
    const map = mapRef.current
    if (!map) return

    for (const [vid, t] of Object.entries(telemetry)) {
      const pos = toLatLng(t.position.x, t.position.y)
      const popup =
        `<div style="font-size:12px;color:#e2e8f0">
           <div style="font-family:monospace;color:#10b981">${vid}</div>
           <div>${t.status}</div>
           <div>battery: ${t.battery.toFixed(1)}%</div>
           <div>alt: ${t.position.z.toFixed(1)} m</div>
         </div>`

      if (markersRef.current[vid]) {
        markersRef.current[vid].setLatLng(pos)
        markersRef.current[vid].bindPopup(popup)
      } else {
        const m = L.marker(pos).addTo(map)
        m.bindPopup(popup)
        markersRef.current[vid] = m
      }
    }

    for (const vid of Object.keys(markersRef.current)) {
      if (!telemetry[vid]) {
        markersRef.current[vid].remove()
        delete markersRef.current[vid]
      }
    }
  }, [telemetry])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      await axios.post('/sim/vehicles', { name })
      setName('')
      await fetchIds()
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Create failed')
    } finally {
      setBusy(false)
    }
  }

  const remove = async (id: string) => {
    if (!confirm(`Delete vehicle ${id}?`)) return
    try {
      await axios.delete(`/sim/vehicles/${id}`)
      await fetchIds()
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Delete failed')
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-3xl font-bold text-emerald-400">Vehicles</h1>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      )}

      <form onSubmit={create} className="bg-slate-800 p-4 rounded flex gap-3 items-end">
        <div className="flex-1">
          <label className="block text-sm mb-1 text-slate-400">New vehicle name</label>
          <input
            className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 focus:outline-none focus:border-emerald-500"
            value={name}
            onChange={e => setName(e.target.value)}
            placeholder="e.g. alpha-1"
            required
          />
        </div>
        <button
          type="submit"
          disabled={busy}
          className="bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium transition"
        >
          {busy ? 'Creating…' : 'Create Vehicle'}
        </button>
      </form>

      <div
        ref={mapContainerRef}
        style={{
          height: '500px',
          width: '100%',
          borderRadius: '0.5rem',
          border: '1px solid #1e293b',
        }}
      />

      {ids.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">
          No vehicles. Create one above.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {ids.map(id => {
            const t = telemetry[id]
            return (
              <div key={id} className="bg-slate-800 p-4 rounded">
                <div className="flex items-center justify-between mb-3">
                  <div>
                    <div className="font-mono text-sm text-emerald-400">{id}</div>
                    <div className="text-xs text-slate-500">{t?.status ?? 'connecting…'}</div>
                  </div>
                  <button onClick={() => remove(id)} className="text-red-400 hover:text-red-300 text-xs">
                    delete
                  </button>
                </div>
                {t && (
                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <div>
                      <div className="text-slate-500">Pos (x,y,z)</div>
                      <div className="font-mono text-slate-300">
                        {t.position.x.toFixed(1)}, {t.position.y.toFixed(1)}, {t.position.z.toFixed(1)}
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-500">Heading</div>
                      <div className="font-mono text-slate-300">{t.heading.toFixed(0)}°</div>
                    </div>
                    <div>
                      <div className="text-slate-500">Battery</div>
                      <div className={`font-mono ${t.battery < 20 ? 'text-red-400' : 'text-slate-300'}`}>
                        {t.battery.toFixed(1)}%
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-500">Health</div>
                      <div className="font-mono">
                        <span className={t.gps_ok ? 'text-emerald-400' : 'text-red-400'}>GPS</span>
                        {' / '}
                        <span className={t.motor_ok ? 'text-emerald-400' : 'text-red-400'}>MOT</span>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
