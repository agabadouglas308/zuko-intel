import { useEffect, useRef, useState, FormEvent } from 'react'
import axios from 'axios'
import { MapContainer, TileLayer, Marker, Popup, Circle } from 'react-leaflet'
import L from 'leaflet'
import iconUrl from 'leaflet/dist/images/marker-icon.png'
import iconShadow from 'leaflet/dist/images/marker-shadow.png'

// Fix Leaflet's default icon path issue in Vite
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

// Base coordinate: sim origin (0,0) maps to this lat/lng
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

  // Poll vehicle IDs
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

  // Manage a WebSocket per vehicle
  useEffect(() => {
    // Close sockets for vehicles that no longer exist
    for (const vid of Object.keys(wsRefs.current)) {
      if (!ids.includes(vid)) {
        wsRefs.current[vid].close()
        delete wsRefs.current[vid]
      }
    }

    // Open sockets for new vehicles
    for (const vid of ids) {
      if (wsRefs.current[vid]) continue
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
      const url = `${proto}://${window.location.host}/sim/vehicles/${vid}/ws`
      const ws = new WebSocket(url)
      ws.onmessage = (msg) => {
        try {
          const data: Telemetry = JSON.parse(msg.data)
          if (data.error) return
          setTelemetry(prev => ({ ...prev, [vid]: data }))
        } catch { /* ignore */ }
      }
      ws.onclose = () => {
        delete wsRefs.current[vid]
      }
      wsRefs.current[vid] = ws
    }
  }, [ids])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      for (const ws of Object.values(wsRefs.current)) ws.close()
    }
  }, [])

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

  const positions = Object.values(telemetry).map(t => toLatLng(t.position.x, t.position.y))
  const center: [number, number] = positions.length
    ? [
        positions.reduce((s, p) => s + p[0], 0) / positions.length,
        positions.reduce((s, p) => s + p[1], 0) / positions.length,
      ]
    : [BASE_LAT, BASE_LNG]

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

      {ids.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">
          No vehicles. Create one above.
        </div>
      ) : (
        <>
          <div className="bg-slate-800 rounded overflow-hidden h-96">
            <MapContainer
              center={center}
              zoom={17}
              style={{ height: '100%', width: '100%' }}
              key={positions.length === 0 ? 'empty' : 'ready'}
            >
              <TileLayer
                url="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png"
                attribution='&copy; OpenStreetMap &copy; CARTO'
              />
              {/* Geofence rectangle (±500m) */}
              <Circle
                center={[BASE_LAT, BASE_LNG]}
                radius={500}
                pathOptions={{ color: '#10b981', fillOpacity: 0.05, weight: 1 }}
              />
              {/* Origin */}
              <Marker position={[BASE_LAT, BASE_LNG]}>
                <Popup>Home / Origin (0,0)</Popup>
              </Marker>
              {/* Vehicles */}
              {Object.entries(telemetry).map(([vid, t]) => {
                const pos = toLatLng(t.position.x, t.position.y)
                return (
                  <Marker key={vid} position={pos}>
                    <Popup>
                      <div className="text-xs">
                        <div className="font-mono text-emerald-400">{vid}</div>
                        <div>{t.status}</div>
                        <div>battery: {t.battery.toFixed(1)}%</div>
                        <div>alt: {t.position.z.toFixed(1)} m</div>
                      </div>
                    </Popup>
                  </Marker>
                )
              })}
            </MapContainer>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {ids.map(id => {
              const t = telemetry[id]
              return (
                <div key={id} className="bg-slate-800 p-4 rounded">
                  <div className="flex items-center justify-between mb-3">
                    <div>
                      <div className="font-mono text-sm text-emerald-400">{id}</div>
                      <div className="text-xs text-slate-500">
                        {t?.status ?? 'connecting…'}
                      </div>
                    </div>
                    <button
                      onClick={() => remove(id)}
                      className="text-red-400 hover:text-red-300 text-xs"
                    >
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
        </>
      )}
    </div>
  )
}
