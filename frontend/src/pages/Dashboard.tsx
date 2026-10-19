import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Clock3,
  Crosshair,
  MapPin,
  Plane,
  Plus,
  Radio,
  RefreshCw,
  ShieldAlert,
  Target,
  Wifi,
  WifiOff,
} from 'lucide-react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import axios from '../api'
import { useAuth } from '../auth'
import { cartoAttribution, cartoDarkTileUrl } from '../mapConfig'
import './Dashboard.css'

type Mission = {
  id: string
  name: string
  state: string
  mission_type: string
  created_at: string | null
}

type Coordinate = { lat: number; lng: number }
type Vehicle = {
  id: string
  status?: string
  battery?: number
  global?: Coordinate & { alt_msl?: number }
  telemetryAvailable: boolean
}
type Track = {
  id: string
  object_class?: string
  status?: string
  threat_level?: string
  confidence?: number
  lat: number | null
  lng: number | null
}
type Zone = { name?: string; polygon?: Coordinate[]; max_altitude_m?: number }
type MissionEvent = {
  missionId: string
  missionName: string
  timestamp: string | null
  event_type: string
  actor: string
  details: Record<string, unknown>
}
type FeedSeverity = 'info' | 'warn' | 'critical'
type FeedFilter = 'all' | FeedSeverity

type Overview = {
  health: { status?: string; database?: string; version?: string } | null
  missions: Mission[] | null
  vehicles: Vehicle[] | null
  tracks: Track[] | null
  zones: Zone[]
  origin: Coordinate | null
  events: MissionEvent[]
  unavailable: string[]
  lastUpdated: Date | null
}

const EMPTY_OVERVIEW: Overview = {
  health: null,
  missions: null,
  vehicles: null,
  tracks: null,
  zones: [],
  origin: null,
  events: [],
  unavailable: [],
  lastUpdated: null,
}

const DEFAULT_ORIGIN: Coordinate = { lat: 51.5074, lng: -0.1278 }
const ACTIVE_STATES = new Set(['approved', 'executing', 'paused', 'planning'])
const MISSION_STATE_LABELS: Record<string, string> = {
  awaiting_approval: 'Awaiting approval',
  approved: 'Approved',
  executing: 'Executing',
  paused: 'Paused',
  completed: 'Completed',
  failed: 'Failed',
  aborted: 'Aborted',
  draft: 'Draft',
  planning: 'Planning',
}

function eventSeverity(type: string): FeedSeverity {
  const value = type.toLowerCase()
  if (/(fail|lost|violation|failsafe|abort|critical)/.test(value)) return 'critical'
  if (/(approval|warn|pause|recover)/.test(value)) return 'warn'
  return 'info'
}

function eventLabel(type: string) {
  return type.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function eventDescription(event: MissionEvent) {
  const details = event.details || {}
  const taskType = details.task_type
  const vehicleId = details.vehicle_id
  if (taskType && vehicleId) return `${String(vehicleId)} · ${String(taskType)} task`
  if (vehicleId) return `${String(vehicleId)} · ${event.missionName}`
  if (event.event_type === 'approval_requested') return `${event.missionName} is waiting for review`
  if (event.event_type === 'mission_approved') return `${event.missionName} approved by ${event.actor}`
  if (/fail|violation|failsafe/.test(event.event_type)) return `${event.missionName} needs operator attention`
  return event.missionName
}

function formatTime(value: string | null) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

function markerIcon(kind: 'vehicle' | 'track', color: string) {
  const glyph = kind === 'vehicle' ? '▲' : '•'
  return L.divIcon({
    className: 'ops-map-marker-wrap',
    html: `<span class="ops-map-marker ops-map-marker--${kind}" style="--marker-color:${color}">${glyph}</span>`,
    iconSize: kind === 'vehicle' ? [34, 34] : [26, 26],
    iconAnchor: kind === 'vehicle' ? [17, 17] : [13, 13],
  })
}

function popupContent(title: string, detail: string) {
  const wrapper = document.createElement('div')
  const heading = document.createElement('strong')
  const body = document.createElement('div')
  heading.textContent = title
  body.textContent = detail
  wrapper.append(heading, body)
  return wrapper
}

export default function Dashboard() {
  const { user } = useAuth()
  const [overview, setOverview] = useState<Overview>(EMPTY_OVERVIEW)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [clock, setClock] = useState(() => new Date())
  const [feedFilter, setFeedFilter] = useState<FeedFilter>('all')
  const [visibleLayers, setVisibleLayers] = useState({ vehicles: true, tracks: true, zones: true })
  const [mapReady, setMapReady] = useState(false)
  const [mapError, setMapError] = useState(false)

  const mapElementRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<L.Map | null>(null)
  const vehicleLayerRef = useRef<L.LayerGroup | null>(null)
  const trackLayerRef = useRef<L.LayerGroup | null>(null)
  const zoneLayerRef = useRef<L.LayerGroup | null>(null)
  const requestSequence = useRef(0)

  const fetchOverview = useCallback(async () => {
    const sequence = ++requestSequence.current
    setRefreshing(true)

    const results = await Promise.allSettled([
      axios.get('/health'),
      axios.get('/missions'),
      axios.get('/sim/vehicles'),
      axios.get('/sim/config'),
      axios.get('/sim/airspace'),
      axios.get('/tracks?limit=100'),
    ])
    if (sequence !== requestSequence.current) return

    const healthResult = results[0]
    const missionsResult = results[1]
    const vehicleIdsResult = results[2]
    const configResult = results[3]
    const airspaceResult = results[4]
    const tracksResult = results[5]

    const missions = missionsResult.status === 'fulfilled' ? missionsResult.value.data as Mission[] : null
    const vehicleIds = vehicleIdsResult.status === 'fulfilled'
      ? (vehicleIdsResult.value.data.vehicles || []) as string[]
      : null
    const vehicleResults = vehicleIds
      ? await Promise.all(vehicleIds.map(async (id): Promise<Vehicle> => {
          try {
            const response = await axios.get(`/sim/vehicles/${encodeURIComponent(id)}/telemetry`)
            return { id, ...response.data, telemetryAvailable: true }
          } catch {
            return { id, telemetryAvailable: false }
          }
        }))
      : null

    const recentMissions = (missions || []).slice(0, 8)
    const eventResults = await Promise.all(recentMissions.map(async (mission) => {
      try {
        const response = await axios.get(`/missions/${encodeURIComponent(mission.id)}/events`)
        return (response.data as Omit<MissionEvent, 'missionId' | 'missionName'>[]).map((event) => ({
          ...event,
          missionId: mission.id,
          missionName: mission.name,
        }))
      } catch {
        return []
      }
    }))
    if (sequence !== requestSequence.current) return

    const unavailable: string[] = []
    if (healthResult.status === 'rejected') unavailable.push('backend status')
    if (missionsResult.status === 'rejected') unavailable.push('missions')
    if (vehicleIdsResult.status === 'rejected') unavailable.push('fleet')
    if (tracksResult.status === 'rejected') unavailable.push('tracks')
    if (configResult.status === 'rejected') unavailable.push('map origin')

    setOverview({
      health: healthResult.status === 'fulfilled' ? healthResult.value.data : null,
      missions,
      vehicles: vehicleResults,
      tracks: tracksResult.status === 'fulfilled' ? (tracksResult.value.data.items || []) : null,
      zones: airspaceResult.status === 'fulfilled' ? (airspaceResult.value.data.restricted_zones || []) : [],
      origin: configResult.status === 'fulfilled' ? configResult.value.data.origin : null,
      events: eventResults.flat().sort((a, b) => new Date(b.timestamp || 0).getTime() - new Date(a.timestamp || 0).getTime()).slice(0, 24),
      unavailable,
      lastUpdated: new Date(),
    })
    setLoading(false)
    setRefreshing(false)
  }, [])

  useEffect(() => {
    document.title = 'Mission control — ZukoIntel'
    return () => { document.title = 'ZukoIntel' }
  }, [])

  useEffect(() => {
    const initialFetch = window.setTimeout(() => void fetchOverview(), 0)
    const poll = window.setInterval(() => void fetchOverview(), 10_000)
    const timer = window.setInterval(() => setClock(new Date()), 1000)
    return () => {
      window.clearTimeout(initialFetch)
      window.clearInterval(poll)
      window.clearInterval(timer)
      requestSequence.current += 1
    }
  }, [fetchOverview])

  useEffect(() => {
    if (!mapElementRef.current || mapRef.current) return
    try {
      const map = L.map(mapElementRef.current, {
        center: [DEFAULT_ORIGIN.lat, DEFAULT_ORIGIN.lng],
        zoom: 13,
        zoomControl: false,
        attributionControl: true,
      })
      L.control.zoom({ position: 'bottomright' }).addTo(map)
      L.tileLayer(cartoDarkTileUrl, {
        attribution: cartoAttribution,
        maxZoom: 19,
      }).addTo(map)
      const zones = L.layerGroup().addTo(map)
      const vehicles = L.layerGroup().addTo(map)
      const tracks = L.layerGroup().addTo(map)
      mapRef.current = map
      zoneLayerRef.current = zones
      vehicleLayerRef.current = vehicles
      trackLayerRef.current = tracks
      window.setTimeout(() => setMapReady(true), 0)
      window.setTimeout(() => map.invalidateSize(), 120)
    } catch {
      window.setTimeout(() => setMapError(true), 0)
    }
    return () => {
      mapRef.current?.remove()
      mapRef.current = null
      zoneLayerRef.current = null
      vehicleLayerRef.current = null
      trackLayerRef.current = null
    }
  }, [])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !overview.origin) return
    map.setView([overview.origin.lat, overview.origin.lng], map.getZoom())
  }, [overview.origin])

  useEffect(() => {
    if (!mapReady) return
    const vehicleLayer = vehicleLayerRef.current
    const trackLayer = trackLayerRef.current
    const zoneLayer = zoneLayerRef.current
    if (!vehicleLayer || !trackLayer || !zoneLayer) return

    vehicleLayer.clearLayers()
    trackLayer.clearLayers()
    zoneLayer.clearLayers()

    for (const vehicle of overview.vehicles || []) {
      if (!vehicle.telemetryAvailable || !vehicle.global) continue
      const status = vehicle.status || 'unknown'
      const color = status === 'idle' ? '#21d6a2' : status === 'flying' ? '#37cfff' : '#f5b942'
      L.marker([vehicle.global.lat, vehicle.global.lng], {
        icon: markerIcon('vehicle', color),
        title: `Vehicle ${vehicle.id}`,
        alt: `Autonomous vehicle ${vehicle.id}`,
      })
        .bindPopup(popupContent(vehicle.id, `${status} · ${vehicle.battery == null ? 'battery unavailable' : `${Math.round(vehicle.battery)}% battery`}`))
        .addTo(vehicleLayer)
    }

    for (const track of overview.tracks || []) {
      if (track.lat == null || track.lng == null) continue
      const level = (track.threat_level || '').toLowerCase()
      const color = level === 'hostile' ? '#ff5b61' : level === 'suspicious' ? '#ffad4d' : '#42c8ff'
      L.marker([track.lat, track.lng], {
        icon: markerIcon('track', color),
        title: `${track.threat_level || 'Unknown'} track: ${track.object_class || track.id}`,
        alt: `Tracked object ${track.object_class || track.id}`,
      })
        .bindPopup(popupContent(track.object_class || 'Tracked object', `${track.threat_level || 'unknown threat'} · ${track.status || 'unclassified'}`))
        .addTo(trackLayer)
    }

    for (const zone of overview.zones) {
      if (!zone.polygon || zone.polygon.length < 3) continue
      const polygon = zone.polygon.map((point) => [point.lat, point.lng] as [number, number])
      const layer = L.polygon(polygon, {
        color: '#ff5b61',
        weight: 1.5,
        fillColor: '#ed354d',
        fillOpacity: 0.16,
      })
      const label = document.createElement('span')
      label.textContent = `${zone.name || 'Restricted area'} · ceiling ${zone.max_altitude_m ?? '—'} m`
      layer.bindTooltip(label)
      layer.addTo(zoneLayer)
    }
  }, [mapReady, overview.vehicles, overview.tracks, overview.zones])

  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    const layerState = [
      [vehicleLayerRef.current, visibleLayers.vehicles],
      [trackLayerRef.current, visibleLayers.tracks],
      [zoneLayerRef.current, visibleLayers.zones],
    ] as const
    for (const [layer, visible] of layerState) {
      if (!layer) continue
      if (visible && !map.hasLayer(layer)) layer.addTo(map)
      if (!visible && map.hasLayer(layer)) map.removeLayer(layer)
    }
  }, [mapReady, visibleLayers])

  const missions = overview.missions || []
  const vehicles = overview.vehicles || []
  const tracks = overview.tracks || []
  const pendingMissions = missions.filter((mission) => mission.state === 'awaiting_approval')
  const activeMissions = missions.filter((mission) => ACTIVE_STATES.has(mission.state))
  const onlineVehicles = vehicles.filter((vehicle) => vehicle.telemetryAvailable)
  const idleVehicles = onlineVehicles.filter((vehicle) => vehicle.status === 'idle')
  const unavailableVehicles = vehicles.filter((vehicle) => !vehicle.telemetryAvailable)
  const reviewTracks = tracks.filter((track) => ['hostile', 'suspicious'].includes((track.threat_level || '').toLowerCase()))
  const filteredEvents = overview.events.filter((event) => feedFilter === 'all' || eventSeverity(event.event_type) === feedFilter)
  const displayedEvents = filteredEvents.slice(0, 12)
  const backendOnline = overview.health?.status === 'ok'

  const toggleLayer = (layer: keyof typeof visibleLayers) => {
    setVisibleLayers((current) => ({ ...current, [layer]: !current[layer] }))
  }

  return (
    <div className="ops-dashboard">
      <header className="ops-header">
        <div className="ops-heading">
          <span className="ops-eyebrow"><span className="ops-live-dot" /> Operations / mission control</span>
          <h1>Mission control</h1>
          <p>Monitor autonomous missions, vehicle links, and the operating picture.</p>
        </div>
        <div className="ops-header-actions">
          <div className="ops-clock" aria-label={`Local time ${clock.toLocaleTimeString()}`}>
            <span>LOCAL TIME</span>
            <strong>{clock.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })}</strong>
          </div>
          <Link className="ops-primary-action" to="/missions/new"><Plus size={16} /> New mission</Link>
        </div>
      </header>

      <section className="ops-statusbar" aria-label="Platform status">
        <div className={`ops-connectivity ${backendOnline ? 'is-online' : 'is-offline'}`}>
          {backendOnline ? <Wifi size={15} /> : <WifiOff size={15} />}
          <span>{backendOnline ? 'Platform online' : loading ? 'Connecting to platform' : 'Platform unavailable'}</span>
          <i />
          <span>Database {overview.health?.database || 'status unknown'}</span>
        </div>
        <div className="ops-fleet-summary">
          <Plane size={15} />
          <span>Fleet</span>
          <strong>{overview.vehicles == null ? '—' : `${onlineVehicles.length} online`}</strong>
          <b>/</b>
          <strong>{overview.vehicles == null ? '—' : `${idleVehicles.length} idle`}</strong>
          <b>/</b>
          <strong>{overview.missions == null ? '—' : `${missions.filter((mission) => mission.state === 'executing').length} executing`}</strong>
        </div>
        <div className="ops-operator"><span>Operator</span><strong>{user?.username || '—'}</strong><small>{user?.role || '—'}</small></div>
      </section>

      {overview.unavailable.length > 0 && (
        <div className="ops-inline-alert" role="status">
          <AlertTriangle size={16} />
          <span>Some live data is unavailable: {overview.unavailable.join(', ')}.</span>
          <button type="button" onClick={() => void fetchOverview()} disabled={refreshing}>
            <RefreshCw size={14} className={refreshing ? 'ops-spin' : ''} /> Retry
          </button>
        </div>
      )}

      <div className="ops-alert-strip" aria-label="Operational alerts">
        <Link className={`ops-alert-chip ${pendingMissions.length ? 'is-warning' : 'is-clear'}`} to="/missions">
          {pendingMissions.length ? <Clock3 size={17} /> : <CheckCircle2 size={17} />}
          <strong>{overview.missions == null ? '—' : pendingMissions.length}</strong>
          <span>{pendingMissions.length === 1 ? 'mission awaiting approval' : 'missions awaiting approval'}</span>
          <ArrowUpRight size={14} />
        </Link>
        <Link className={`ops-alert-chip ${unavailableVehicles.length ? 'is-critical' : 'is-clear'}`} to="/vehicles">
          {unavailableVehicles.length ? <WifiOff size={17} /> : <Radio size={17} />}
          <strong>{overview.vehicles == null ? '—' : unavailableVehicles.length}</strong>
          <span>{unavailableVehicles.length === 1 ? 'telemetry gap' : 'telemetry gaps'}</span>
          <ArrowUpRight size={14} />
        </Link>
        <div className="ops-refresh-note" aria-live="polite">
          {refreshing ? <RefreshCw size={13} className="ops-spin" /> : <span className="ops-refresh-dot" />}
          {overview.lastUpdated ? `Updated ${formatTime(overview.lastUpdated.toISOString())}` : 'Waiting for first update'}
        </div>
      </div>

      <main className="ops-main-grid">
        <aside className="ops-panel ops-decisions-panel">
          <div className="ops-panel-heading">
            <div><span className="ops-eyebrow">Command queue</span><h2>Decisions</h2></div>
            <Link to="/missions" className="ops-icon-link" aria-label="Open missions"><ArrowUpRight size={17} /></Link>
          </div>
          <Link to="/missions" className="ops-decision-row tone-amber">
            <span className="ops-decision-icon"><Clock3 size={17} /></span>
            <span className="ops-decision-copy"><strong>{overview.missions == null ? '—' : pendingMissions.length}</strong><span>Approvals</span><small>Policy review required</small></span>
            <ArrowUpRight size={15} />
          </Link>
          <Link to="/vehicles" className={`ops-decision-row ${unavailableVehicles.length ? 'tone-red' : 'tone-cyan'}`}>
            <span className="ops-decision-icon">{unavailableVehicles.length ? <ShieldAlert size={17} /> : <Radio size={17} />}</span>
            <span className="ops-decision-copy"><strong>{overview.vehicles == null ? '—' : unavailableVehicles.length}</strong><span>Link health</span><small>{unavailableVehicles.length ? 'Telemetry not responding' : `${onlineVehicles.length} reporting assets`}</small></span>
            <ArrowUpRight size={15} />
          </Link>
          <Link to="/threat-map" className={`ops-decision-row ${reviewTracks.length ? 'tone-red' : 'tone-cyan'}`}>
            <span className="ops-decision-icon"><Crosshair size={17} /></span>
            <span className="ops-decision-copy"><strong>{overview.tracks == null ? '—' : reviewTracks.length}</strong><span>Tracks to review</span><small>{tracks.length} active tracks in view</small></span>
            <ArrowUpRight size={15} />
          </Link>
          <div className="ops-panel-footnote"><Activity size={14} /> {activeMissions.length} active mission{activeMissions.length === 1 ? '' : 's'} across this tenant</div>
        </aside>

        <section className="ops-panel ops-map-panel" aria-label="Live operational map">
          <div className="ops-map-heading">
            <div><span className="ops-eyebrow">Live operating picture</span><h2>Mission map</h2></div>
            <div className="ops-map-location"><MapPin size={14} /> {overview.origin ? `${overview.origin.lat.toFixed(3)}, ${overview.origin.lng.toFixed(3)}` : 'Origin unavailable'}</div>
          </div>
          <div className="ops-map-frame">
            <div ref={mapElementRef} className="ops-map-canvas" aria-label="Map showing vehicles, tracks, and restricted airspace" aria-describedby="ops-map-summary" />
            <p className="sr-only" id="ops-map-summary">
              Map centered on the configured operating origin. {onlineVehicles.length} vehicles, {tracks.length} tracks, and {overview.zones.length} restricted airspace zones are currently reported. Use the layer buttons to show or hide each category.
            </p>
            {mapError && <div className="ops-map-message" role="alert">Map could not initialize. Check the CARTO basemap configuration.</div>}
            {!mapError && loading && <div className="ops-map-loading"><RefreshCw size={15} className="ops-spin" /> Loading live map data</div>}
            <div className="ops-map-legend" aria-label="Map layers">
              <button type="button" aria-pressed={visibleLayers.vehicles} onClick={() => toggleLayer('vehicles')}><i className="legend-vehicle" /> Vehicles</button>
              <button type="button" aria-pressed={visibleLayers.tracks} onClick={() => toggleLayer('tracks')}><i className="legend-track" /> Tracks</button>
              <button type="button" aria-pressed={visibleLayers.zones} onClick={() => toggleLayer('zones')}><i className="legend-zone" /> Restricted zones</button>
            </div>
            <div className="ops-map-counts"><span><Plane size={13} /> {overview.vehicles == null ? '—' : onlineVehicles.length}</span><span><Crosshair size={13} /> {overview.tracks == null ? '—' : tracks.length}</span></div>
          </div>
        </section>

        <aside className="ops-panel ops-feed-panel">
          <div className="ops-panel-heading ops-feed-heading">
            <div><span className="ops-eyebrow">Mission events</span><h2>Live feed <span className="ops-live-dot" /></h2></div>
            <span className="ops-feed-updated">10 sec refresh</span>
          </div>
          <div className="ops-feed-filters" role="group" aria-label="Filter mission events">
            {(['all', 'info', 'warn', 'critical'] as FeedFilter[]).map((filter) => (
              <button key={filter} type="button" aria-pressed={feedFilter === filter} onClick={() => setFeedFilter(filter)}>
                {filter === 'all' ? 'All' : filter}
              </button>
            ))}
          </div>
          <div className="ops-feed-list" aria-live="polite" aria-relevant="additions text">
            {loading && displayedEvents.length === 0 ? (
              <div className="ops-feed-empty"><RefreshCw size={16} className="ops-spin" /> Loading mission events</div>
            ) : displayedEvents.length === 0 ? (
              <div className="ops-feed-empty"><Activity size={18} /><strong>No matching mission events</strong><span>Events appear here as missions progress.</span></div>
            ) : displayedEvents.map((event, index) => {
              const severity = eventSeverity(event.event_type)
              return (
                <Link to={`/missions/${event.missionId}`} className={`ops-feed-event severity-${severity}`} key={`${event.missionId}-${event.timestamp}-${event.event_type}-${index}`}>
                  <time>{formatTime(event.timestamp)}</time>
                  <span className="ops-feed-kind">{eventLabel(event.event_type)}</span>
                  <span className="ops-feed-description">{eventDescription(event)}</span>
                  <ArrowUpRight size={13} className="ops-feed-open" />
                </Link>
              )
            })}
          </div>
          <Link to="/missions" className="ops-feed-footer">Open mission board <ArrowUpRight size={14} /></Link>
        </aside>
      </main>

      <section className="ops-panel ops-mission-board">
        <div className="ops-board-heading">
          <div><span className="ops-eyebrow">Current tasking</span><h2>Mission board</h2></div>
          <Link to="/missions" className="ops-text-link">All missions <ArrowUpRight size={14} /></Link>
        </div>
        {overview.missions == null ? (
          <div className="ops-board-empty"><AlertTriangle size={16} /> Mission list is unavailable. Use Retry above to reconnect.</div>
        ) : missions.length === 0 ? (
          <div className="ops-board-empty"><Target size={17} /><span>No missions are assigned yet.</span><Link to="/missions/new">Create a mission <ArrowUpRight size={13} /></Link></div>
        ) : (
          <div className="ops-mission-list">
            {missions.slice(0, 5).map((mission) => (
              <Link to={`/missions/${mission.id}`} className="ops-mission-row" key={mission.id}>
                <span className={`ops-mission-state state-${mission.state}`}><i />{MISSION_STATE_LABELS[mission.state] || eventLabel(mission.state)}</span>
                <strong>{mission.name}</strong>
                <span className="ops-mission-type">{eventLabel(mission.mission_type)}</span>
                <span className="ops-mission-created">{mission.created_at ? formatTime(mission.created_at) : '—'}</span>
                <ArrowDownRight size={15} />
              </Link>
            ))}
          </div>
        )}
      </section>

      <footer className="ops-footer">
        <span><span className={`ops-status-dot ${backendOnline ? 'is-online' : ''}`} /> Platform {backendOnline ? 'connected' : 'status unknown'}</span>
        <span>{overview.health?.version ? `Build ${overview.health.version}` : 'Build info unavailable'}</span>
        <span>{overview.lastUpdated ? `Snapshot ${overview.lastUpdated.toLocaleTimeString()}` : 'No snapshot yet'}</span>
      </footer>
    </div>
  )
}
