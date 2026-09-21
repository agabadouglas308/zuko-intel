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
  global?: { lat: number; lng: number; alt_msl: number }
  heading: number
  battery: number
  status: string
  gps_ok: boolean
  motor_ok: boolean
}

interface SimOrigin {
  lat: number
  lng: number
  alt_msl: number
}

interface Weather {
  temperature_c: number
  humidity_pct: number
  wind_speed_mps: number
  wind_direction_deg: number
  wind_north_mps: number
  wind_east_mps: number
  visibility_m: number
  source: string
}

const METERS_PER_DEG_LAT = 111320

export default function Vehicles() {
  const [ids, setIds] = useState<string[]>([])
  const [telemetry, setTelemetry] = useState<Record<string, Telemetry>>({})
  const [origin, setOrigin] = useState<SimOrigin | null>(null)
  const [weather, setWeather] = useState<Weather | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const wsRefs = useRef<Record<string, WebSocket>>({})
  const mapContainerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const markersRef = useRef<Record<string, L.Marker>>({})
  const circleRef = useRef<L.Circle | null>(null)

  // Load origin first
  useEffect(() => {
    axios.get('/sim/config')
      .then(r => setOrigin(r.data.origin))
      .catch(() => setError('Could not load simulation origin'))

    const fetchWeather = () => {
      axios.get('/sim/weather')
        .then(r => setWeather(r.data))
        .catch(() => {})
    }
    fetchWeather()
    const wid = setInterval(fetchWeather, 60000)
    return () => clearInterval(wid)
  }, [])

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

  // Initialize map when origin is available
  useEffect(() => {
    if (!origin || !mapContainerRef.current || mapRef.current) return

    const map = L.map(mapContainerRef.current, {
      center: [origin.lat, origin.lng],
      zoom: 15,
    })

    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; OpenStreetMap &copy; CARTO',
      maxZoom: 19,
      subdomains: 'abcd',
    }).addTo(map)

    circleRef.current = L.circle([origin.lat, origin.lng], {
      radius: 500,
      color: '#10b981',
      fillOpacity: 0.05,
      weight: 1,
    }).addTo(map)

    L.marker([origin.lat, origin.lng])
      .addTo(map)
      .bindPopup(
        `<div style="font-size:12px">
          <b>Home / Origin</b><br/>
          ${origin.lat.toFixed(5)}, ${origin.lng.toFixed(5)}<br/>
          alt MSL: ${origin.alt_msl.toFixed(1)} m
        </div>`
      )

    mapRef.current = map
    setTimeout(() => map.invalidateSize(), 200)

    return () => {
      map.remove()
      mapRef.current = null
    }
  }, [origin])

  // Manage one WebSocket per vehicle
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

  // Sync markers with telemetry
  useEffect(() => {
    const map = mapRef.current
    if (!map || !origin) return

    for (const [vid, t] of Object.entries(telemetry)) {
      // Use global coords if the backend gave them, otherwise convert locally
      let lat: number, lng: number
      if (t.global) {
        lat = t.global.lat
        lng = t.global.lng
      } else {
        lat = origin.lat + t.position.y / METERS_PER_DEG_LAT
        lng = origin.lng + t.position.x / (METERS_PER_DEG_LAT * Math.cos((origin.lat * Math.PI) / 180))
      }
      const pos: [number, number] = [lat, lng]

      const popup = `
        <div style="font-size:12px;color:#e2e8f0">
          <div style="font-family:monospace;color:#10b981">${vid}</div>
          <div>${t.status}</div>
          <div>battery: ${t.battery.toFixed(1)}%</div>
          <div>alt AGL: ${t.position.z.toFixed(1)} m</div>
          <div>lat/lng: ${lat.toFixed(5)}, ${lng.toFixed(5)}</div>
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
  }, [telemetry, origin])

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
      <div className="flex items-start justify-between">
        <h1 className="text-3xl font-bold text-emerald-400">Vehicles</h1>
        <div className="flex gap-6 items-start">
          {weather && (
            <div className="text-right text-xs text-slate-500">
              <div>Weather (live)</div>
              <div className="font-mono text-slate-300">
                {weather.temperature_c.toFixed(1)}°C
                {' · '}
                {weather.wind_speed_mps.toFixed(1)} m/s @ {weather.wind_direction_deg.toFixed(0)}°
              </div>
              <div className="text-slate-500">
                vis {(weather.visibility_m / 1000).toFixed(1)} km · hum {weather.humidity_pct.toFixed(0)}%
              </div>
            </div>
          )}
          {origin && (
            <div className="text-right text-xs text-slate-500">
              <div>Origin</div>
              <div className="font-mono">
                {origin.lat.toFixed(5)}, {origin.lng.toFixed(5)}
              </div>
            </div>
          )}
        </div>
      </div>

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
                      <div className="text-slate-500">Local (x,y,z)</div>
                      <div className="font-mono text-slate-300">
                        {t.position.x.toFixed(1)}, {t.position.y.toFixed(1)}, {t.position.z.toFixed(1)}
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-500">Global</div>
                      <div className="font-mono text-slate-300 text-[10px] leading-tight">
                        {t.global ? (
                          <>
                            {t.global.lat.toFixed(5)}<br/>{t.global.lng.toFixed(5)}
                          </>
                        ) : (
                          <span className="text-slate-500">-</span>
                        )}
                      </div>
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
