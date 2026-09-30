import { useEffect, useRef, useState, type FormEvent } from 'react'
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
  true_position?: { x: number; y: number; z: number }
  velocity: { x: number; y: number; z: number }
  global?: { lat: number; lng: number; alt_msl: number }
  heading: number
  heading_estimated?: number
  battery: number
  status: string
  gps_ok: boolean
  motor_ok: boolean
  sensor_health?: { gps: boolean; baro: boolean; compass: boolean }
  estimation_error_m?: number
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
  visibility_m: number
}

interface Airport {
  id: string
  name: string
  type: string
  lat: number
  lng: number
  distance_km: number
}

interface Aircraft {
  icao24: string
  callsign: string
  lat: number
  lng: number
  altitude_m: number | null
  velocity_mps: number | null
  heading_deg: number | null
}

interface RestrictedZone {
  name: string
  description: string
  polygon: { lat: number; lng: number }[]
  max_altitude_m: number
}

interface Solar {
  is_daylight: boolean
  sun_elevation_deg: number
  sunrise: string | null
  sunset: string | null
  day_length_hours: number | null
  irradiance_wm2: number
}

const METERS_PER_DEG_LAT = 111320

function localToLatLng(origin: SimOrigin, x_east: number, y_north: number): [number, number] {
  const lat = origin.lat + y_north / METERS_PER_DEG_LAT
  const lng = origin.lng + x_east / (METERS_PER_DEG_LAT * Math.cos((origin.lat * Math.PI) / 180))
  return [lat, lng]
}

export default function Vehicles() {
  const [ids, setIds] = useState<string[]>([])
  const [telemetry, setTelemetry] = useState<Record<string, Telemetry>>({})
  const [origin, setOrigin] = useState<SimOrigin | null>(null)
  const [weather, setWeather] = useState<Weather | null>(null)
  const [airports, setAirports] = useState<Airport[]>([])
  const [aircraft, setAircraft] = useState<Aircraft[]>([])
  const [zones, setZones] = useState<RestrictedZone[]>([])
  const [solar, setSolar] = useState<Solar | null>(null)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const wsRefs = useRef<Record<string, WebSocket>>({})
  const mapContainerRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const markerRefs = useRef<Record<string, L.Marker>>({})
  const trueMarkerRefs = useRef<Record<string, L.CircleMarker>>({})
  const errorLineRefs = useRef<Record<string, L.Polyline>>({})
  const airportsLayerRef = useRef<L.LayerGroup | null>(null)
  const aircraftLayerRef = useRef<L.LayerGroup | null>(null)
  const zonesLayerRef = useRef<L.LayerGroup | null>(null)

  // Load origin, weather, airspace
  useEffect(() => {
    axios.get('/sim/config').then(r => setOrigin(r.data.origin)).catch(() => setError('Could not load origin'))

    const fetchWeather = () => axios.get('/sim/weather').then(r => setWeather(r.data)).catch(() => {})
    const fetchAirspace = () => axios.get('/sim/airspace').then(r => {
      setAirports(r.data.airports || [])
      setAircraft(r.data.aircraft || [])
      setZones(r.data.restricted_zones || [])
    }).catch(() => {})

    const fetchSolar = () => axios.get('/sim/solar').then(r => setSolar(r.data)).catch(() => {})

    fetchWeather(); fetchAirspace(); fetchSolar()
    const wid = setInterval(fetchWeather, 60000)
    const aid = setInterval(fetchAirspace, 120000)
    const sid = setInterval(fetchSolar, 300000)
    return () => { clearInterval(wid); clearInterval(aid); clearInterval(sid) }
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

  // Init map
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
    L.circle([origin.lat, origin.lng], {
      radius: 500, color: '#10b981', fillOpacity: 0.05, weight: 1,
    }).addTo(map)
    L.marker([origin.lat, origin.lng]).addTo(map).bindPopup('Home / Origin')
    airportsLayerRef.current = L.layerGroup().addTo(map)
    aircraftLayerRef.current = L.layerGroup().addTo(map)
    zonesLayerRef.current = L.layerGroup().addTo(map)
    mapRef.current = map
    setTimeout(() => map.invalidateSize(), 200)
    return () => { map.remove(); mapRef.current = null }
  }, [origin])

  // WebSocket per vehicle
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
      // Ticket-based auth for WebSockets
      axios.post('/auth/ws-ticket').then(r => {
        const url = `${proto}://${window.location.host}/sim/vehicles/${vid}/ws?ticket=${encodeURIComponent(r.data.ticket)}`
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
      }).catch(() => {})
    }
  }, [ids])

  useEffect(() => () => {
    for (const ws of Object.values(wsRefs.current)) ws.close()
  }, [])

  // Sync vehicle markers (estimated = solid, true = hollow red, error line)
  useEffect(() => {
    const map = mapRef.current
    if (!map || !origin) return

    for (const [vid, t] of Object.entries(telemetry)) {
      const estPos = localToLatLng(origin, t.position.x, t.position.y)
      const truePos = t.true_position
        ? localToLatLng(origin, t.true_position.x, t.true_position.y)
        : estPos

      // Estimated marker (the one the system "sees")
      if (markerRefs.current[vid]) {
        markerRefs.current[vid].setLatLng(estPos)
        markerRefs.current[vid].bindPopup(`
          <div style="font-size:12px;color:#e2e8f0">
            <div style="font-family:monospace;color:#10b981">${vid} (estimated)</div>
            <div>${t.status}</div>
            <div>battery: ${t.battery.toFixed(1)}%</div>
            <div>alt AGL (est): ${t.position.z.toFixed(1)} m</div>
            <div>est error: ${(t.estimation_error_m ?? 0).toFixed(2)} m</div>
          </div>`)
      } else {
        const m = L.marker(estPos).addTo(map)
        m.bindPopup(vid)
        markerRefs.current[vid] = m
      }

      // True position (hollow red circle)
      if (t.true_position) {
        if (trueMarkerRefs.current[vid]) {
          trueMarkerRefs.current[vid].setLatLng(truePos)
        } else {
          const c = L.circleMarker(truePos, {
            radius: 6, color: '#ef4444', fillColor: 'transparent',
            weight: 2, dashArray: '3,3',
          }).addTo(map)
          c.bindPopup(`<div style="font-size:12px">${vid} — true position</div>`)
          trueMarkerRefs.current[vid] = c
        }

        // Error line between estimated and true
        const line = [estPos, truePos]
        if (errorLineRefs.current[vid]) {
          errorLineRefs.current[vid].setLatLngs(line)
        } else {
          errorLineRefs.current[vid] = L.polyline(line, {
            color: '#f59e0b', weight: 1, dashArray: '2,4', opacity: 0.7,
          }).addTo(map)
        }
      }
    }

    // Clean up markers for removed vehicles
    for (const vid of Object.keys(markerRefs.current)) {
      if (!telemetry[vid]) {
        markerRefs.current[vid].remove(); delete markerRefs.current[vid]
        if (trueMarkerRefs.current[vid]) { trueMarkerRefs.current[vid].remove(); delete trueMarkerRefs.current[vid] }
        if (errorLineRefs.current[vid]) { errorLineRefs.current[vid].remove(); delete errorLineRefs.current[vid] }
      }
    }
  }, [telemetry, origin])

  // Airspace layers
  useEffect(() => {
    const a = airportsLayerRef.current
    const c = aircraftLayerRef.current
    const z = zonesLayerRef.current
    if (!a || !c || !z) return

    a.clearLayers()
    for (const ap of airports) {
      L.circleMarker([ap.lat, ap.lng], {
        radius: 6, color: '#fbbf24', fillColor: '#fbbf24', fillOpacity: 0.6, weight: 1,
      }).bindPopup(`<div style="font-size:12px"><b>${ap.name}</b><br/>${ap.id}<br/>${ap.distance_km.toFixed(2)} km</div>`).addTo(a)
    }

    c.clearLayers()
    for (const ac of aircraft) {
      L.circleMarker([ac.lat, ac.lng], {
        radius: 4, color: '#ef4444', fillColor: '#ef4444', fillOpacity: 0.9, weight: 1,
      }).bindPopup(`<div style="font-size:12px"><b>${ac.callsign}</b><br/>alt: ${ac.altitude_m?.toFixed(0) ?? '?'} m</div>`).addTo(c)
    }

    z.clearLayers()
    for (const zone of zones) {
      const latlngs: [number, number][] = zone.polygon.map(p => [p.lat, p.lng])
      L.polygon(latlngs, {
        color: '#dc2626', fillColor: '#dc2626', fillOpacity: 0.15, weight: 2,
      }).bindPopup(`<div style="font-size:12px"><b style="color:#dc2626">${zone.name}</b><br/>ceiling: ${zone.max_altitude_m} m</div>`).addTo(z)
    }
  }, [airports, aircraft, zones])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    setError(''); setBusy(true)
    try {
      await axios.post('/sim/vehicles', { name })
      setName('')
      await fetchIds()
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Create failed')
    } finally { setBusy(false) }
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

  const injectFailure = async (id: string, mode: string, enable: boolean) => {
    try {
      await axios.post(`/sim/vehicles/${id}/failure`, { mode, enable })
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failure injection failed')
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between">
        <h1 className="text-3xl font-bold text-emerald-400">Vehicles</h1>
        <div className="flex gap-6 items-start text-right text-xs text-slate-500">
          {weather && (
            <div>
              <div>Weather (live)</div>
              <div className="font-mono text-slate-300">
                {weather.temperature_c.toFixed(1)}°C · {weather.wind_speed_mps.toFixed(1)} m/s @ {weather.wind_direction_deg.toFixed(0)}°
              </div>
              <div>vis {(weather.visibility_m / 1000).toFixed(1)} km · hum {weather.humidity_pct.toFixed(0)}%</div>
            </div>
          )}
          {solar && (
            <div>
              <div>Sun (live)</div>
              <div className="font-mono text-slate-300">
                {solar.is_daylight ? '☀' : '☾'} {solar.sun_elevation_deg.toFixed(1)}°
              </div>
              <div>
                {solar.irradiance_wm2.toFixed(0)} W/m²
                {solar.day_length_hours ? ` · ${solar.day_length_hours.toFixed(1)} h` : ''}
              </div>
            </div>
          )}
          <div>
            <div>Airspace</div>
            <div className="font-mono text-slate-300">{airports.length} airports · {aircraft.length} aircraft</div>
            <div>{zones.length} restricted zone{zones.length === 1 ? '' : 's'}</div>
          </div>
          {origin && (
            <div>
              <div>Origin</div>
              <div className="font-mono">{origin.lat.toFixed(5)}, {origin.lng.toFixed(5)}</div>
            </div>
          )}
        </div>
      </div>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">{error}</div>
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
        style={{ height: '500px', width: '100%', borderRadius: '0.5rem', border: '1px solid #1e293b' }}
      />

      {ids.length === 0 ? (
        <div className="bg-slate-800 p-8 rounded text-center text-slate-400">No vehicles. Create one above.</div>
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
                  <button onClick={() => remove(id)} className="text-red-400 hover:text-red-300 text-xs">delete</button>
                </div>
                {t && (
                  <>
                    <div className="grid grid-cols-2 gap-2 text-xs">
                      <div>
                        <div className="text-slate-500">True (x,y,z)</div>
                        <div className="font-mono text-slate-300">
                          {t.true_position
                            ? `${t.true_position.x.toFixed(1)}, ${t.true_position.y.toFixed(1)}, ${t.true_position.z.toFixed(1)}`
                            : '-'}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-500">Estimated</div>
                        <div className="font-mono text-emerald-300">
                          {`${t.position.x.toFixed(1)}, ${t.position.y.toFixed(1)}, ${t.position.z.toFixed(1)}`}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-500">Est error</div>
                        <div className={`font-mono ${(t.estimation_error_m ?? 0) > 5 ? 'text-amber-400' : 'text-slate-300'}`}>
                          {(t.estimation_error_m ?? 0).toFixed(2)} m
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
                      <div>
                        <div className="text-slate-500">Sensors</div>
                        <div className="font-mono">
                          <span className={t.sensor_health?.gps ? 'text-emerald-400' : 'text-red-400'}>G</span>
                          {' '}
                          <span className={t.sensor_health?.baro ? 'text-emerald-400' : 'text-red-400'}>B</span>
                          {' '}
                          <span className={t.sensor_health?.compass ? 'text-emerald-400' : 'text-red-400'}>C</span>
                        </div>
                      </div>
                    </div>

                    <div className="mt-3 flex flex-wrap gap-1">
                      <button
                        onClick={() => injectFailure(id, 'gps_loss', true)}
                        className="bg-red-900/50 hover:bg-red-800 text-red-200 text-xs px-2 py-1 rounded"
                      >fail GPS</button>
                      <button
                        onClick={() => injectFailure(id, 'gps_loss', false)}
                        className="bg-slate-700 hover:bg-slate-600 text-xs px-2 py-1 rounded"
                      >fix GPS</button>
                      <button
                        onClick={() => injectFailure(id, 'baro_drift', true)}
                        className="bg-amber-900/50 hover:bg-amber-800 text-amber-200 text-xs px-2 py-1 rounded"
                      >drift baro</button>
                      <button
                        onClick={() => injectFailure(id, 'compass_error', true)}
                        className="bg-amber-900/50 hover:bg-amber-800 text-amber-200 text-xs px-2 py-1 rounded"
                      >compass err</button>
                      <button
                        onClick={() => injectFailure(id, 'compass_error', false)}
                        className="bg-slate-700 hover:bg-slate-600 text-xs px-2 py-1 rounded"
                      >reset</button>
                    </div>
                  </>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
