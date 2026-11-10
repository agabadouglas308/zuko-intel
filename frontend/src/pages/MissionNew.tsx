import { useState, type FormEvent, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import axios from '../api'

interface VehicleInfo {
  id: string
  status: string
  battery: number
  gps_ok: boolean
  motor_ok: boolean
}

// Per-mission-type parameter templates. Used by "Load example" so an
// operator who has not memorised the schema can start from a working
// template instead of a blank textarea. Every example is a valid plan
// for the current PCS and planner.
const PARAMETER_EXAMPLES: Record<string, object> = {
  inspect: {
    target: { x: 30, y: 30, z: 0 },
    cruise_alt: 20,
    inspect_alt: 10,
    hover_seconds: 5,
  },
  patrol: {
    waypoints: [
      { x: 30, y: 0, z: 20 },
      { x: 30, y: 30, z: 20 },
      { x: 0, y: 30, z: 20 },
    ],
    cruise_alt: 20,
    loops: 1,
  },
  search: {
    center: { x: 0, y: 0 },
    width: 60,
    height: 40,
    spacing: 20,
    cruise_alt: 25,
  },
  deliver: {
    pickup: { x: 20, y: 0, z: 10 },
    dropoff: { x: 20, y: 40, z: 10 },
    cruise_alt: 20,
    hover_seconds: 3,
  },
  perimeter: {
    polygon: [
      { x: 0, y: 0, z: 25 },
      { x: 100, y: 0, z: 25 },
      { x: 100, y: 100, z: 25 },
      { x: 0, y: 100, z: 25 },
    ],
    cruise_alt: 25,
    loops: 1,
    close_loop: true,
  },
  grid_scan: {
    center: { x: 0, y: 0 },
    width: 100,
    height: 100,
    spacing: 25,
    overlap_pct: 0,
    cruise_alt: 30,
    sweep_axis: 'x',
  },
  waypoint_list: {
    waypoints: [
      { x: 10, y: 0, z: 20 },
      { x: 10, y: 10, z: 25 },
      { x: 0, y: 10, z: 30 },
    ],
    cruise_alt: 20,
  },
  survey: {
    center: { x: 0, y: 0 },
    width: 60,
    height: 60,
    spacing: 20,
    cruise_alt: 30,
    capture_alt: 15,
    hover_seconds: 3,
  },
  response: {
    target: { x: 100, y: 50, z: 0 },
    standoff_m: 30,
    loiter_seconds: 20,
    cruise_alt: 25,
    approach_heading_deg: 0,
  },
  custom: {
    altitude: 10,
    hover_seconds: 5,
  },
}

const CONSTRAINT_EXAMPLE = {
  max_altitude: 120,
  geofence: { min_x: -500, max_x: 500, min_y: -500, max_y: 500 },
  min_battery_reserve_pct: 25,
}

export default function MissionNew() {
  const nav = useNavigate()
  const [name, setName] = useState('')
  const [objective, setObjective] = useState('')
  const [missionType, setMissionType] = useState('')
  const [useLlm, setUseLlm] = useState(true)
  const [selectedVehicles, setSelectedVehicles] = useState<string[]>([])
  const [vehicles, setVehicles] = useState<VehicleInfo[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  // Manual parameter override
  const [overrideParameters, setOverrideParameters] = useState(false)
  const [parametersJson, setParametersJson] = useState('')
  const [constraintsJson, setConstraintsJson] = useState('')
  const [parametersError, setParametersError] = useState('')

  const refreshVehicles = async () => {
    try {
      const r = await axios.get('/sim/vehicles')
      const ids: string[] = r.data.vehicles || []
      const infos: VehicleInfo[] = []
      for (const id of ids) {
        try {
          const t = await axios.get(`/sim/vehicles/${id}/telemetry`)
          infos.push({
            id,
            status: t.data.status || 'unknown',
            battery: t.data.battery ?? 0,
            gps_ok: t.data.sensor_health?.gps ?? t.data.gps_ok ?? true,
            motor_ok: t.data.motor_ok ?? true,
          })
        } catch {
          infos.push({ id, status: 'unreachable', battery: 0, gps_ok: false, motor_ok: false })
        }
      }
      setVehicles(infos)
    } catch {
      /* ignore */
    }
  }

  useEffect(() => {
    refreshVehicles()
    const id = setInterval(refreshVehicles, 5000)
    return () => clearInterval(id)
  }, [])

  const toggleVehicle = (vid: string) => {
    setSelectedVehicles(prev =>
      prev.includes(vid) ? prev.filter(v => v !== vid) : [...prev, vid]
    )
  }

  const loadParameterExample = () => {
    const type = missionType || 'custom'
    const example = PARAMETER_EXAMPLES[type] || {}
    setParametersJson(JSON.stringify(example, null, 2))
    setParametersError('')
  }

  const loadConstraintExample = () => {
    setConstraintsJson(JSON.stringify(CONSTRAINT_EXAMPLE, null, 2))
  }

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    setParametersError('')

    const payload: any = { name, objective, use_llm: useLlm }
    if (missionType) payload.mission_type = missionType
    if (selectedVehicles.length > 0) payload.vehicle_ids = selectedVehicles

    if (overrideParameters) {
      // Manual parameters need an explicit type. If 'Auto' is still
      // selected, the backend runs the LLM which overwrites both the
      // type and the parameters. Refuse before sending.
      if (!missionType) {
        setParametersError(
          'Manual parameters require a specific mission type. ' +
          'Pick one from the dropdown above (not "Auto"). Otherwise the ' +
          'LLM will infer both the type and the parameters, ignoring ' +
          'what you typed here.'
        )
        return
      }

      if (parametersJson.trim()) {
        try {
          payload.parameters = JSON.parse(parametersJson)
        } catch (e: any) {
          setParametersError(`Parameters JSON is invalid: ${e.message}`)
          return
        }
      }

      if (constraintsJson.trim()) {
        try {
          payload.constraints = JSON.parse(constraintsJson)
        } catch (e: any) {
          setParametersError(`Constraints JSON is invalid: ${e.message}`)
          return
        }
      }

      // Manual parameters disable the LLM so the operator's values win.
      payload.use_llm = false
    }

    setBusy(true)
    try {
      const r = await axios.post('/missions', payload)
      nav(`/missions/${r.data.id}`)
    } catch (err: any) {
      const detail = err?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : JSON.stringify(detail) || 'Creation failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="max-w-2xl space-y-6">
      <h1 className="text-3xl font-bold text-emerald-400">New Mission</h1>

      {error && (
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm whitespace-pre-wrap">
          {error}
        </div>
      )}

      <form onSubmit={submit} className="space-y-4 bg-slate-800 p-6 rounded">
        <div>
          <label className="block text-sm mb-1 text-slate-400">Mission name *</label>
          <input
            className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 focus:outline-none focus:border-emerald-500"
            value={name}
            onChange={e => setName(e.target.value)}
            required
            minLength={1}
            maxLength={120}
          />
        </div>

        <div>
          <label className="block text-sm mb-1 text-slate-400">
            Objective *{' '}
            <span className="text-xs text-slate-500">
              {overrideParameters
                ? `(still required — becomes the mission's "why" in the audit trail)`
                : `(natural language)`}
            </span>
          </label>
          <textarea
            className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 focus:outline-none focus:border-emerald-500 h-24"
            value={objective}
            onChange={e => setObjective(e.target.value)}
            required
            minLength={3}
            placeholder="e.g. Inspect a point 30 meters north at 10 meters altitude"
          />
          {overrideParameters && (
            <div className="text-xs text-slate-500 mt-1 leading-relaxed">
              Still required — this becomes the human-readable "why" on the
              mission record, and is preserved in the audit chain even
              though the LLM is disabled in manual mode.
            </div>
          )}
        </div>

        <div>
          <label className="block text-sm mb-1 text-slate-400">Mission type</label>
          <select
            className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 focus:outline-none focus:border-emerald-500"
            value={missionType}
            onChange={e => setMissionType(e.target.value)}
          >
            <option value="">Auto (use LLM to infer)</option>
            <option value="inspect">inspect — fly to a target, descend, hover, return</option>
            <option value="patrol">patrol — loop through waypoints</option>
            <option value="search">search — lawnmower grid search</option>
            <option value="deliver">deliver — pickup, hover, fly to dropoff, return</option>
            <option value="perimeter">perimeter — sweep a polygon boundary</option>
            <option value="grid_scan">grid_scan — dense sweep with overlap</option>
            <option value="waypoint_list">waypoint_list — operator-supplied waypoints</option>
            <option value="survey">survey — grid with hover at each point</option>
            <option value="response">response — reactive response to a perception event</option>
            <option value="custom">custom — fallback (takeoff, hover, land)</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            id="useLlm"
            checked={useLlm && !overrideParameters}
            onChange={e => setUseLlm(e.target.checked)}
            disabled={overrideParameters}
            className="accent-emerald-600"
          />
          <label
            htmlFor="useLlm"
            className={`text-sm ${overrideParameters ? 'text-slate-500' : 'text-slate-300'}`}
          >
            Use LLM advisor to interpret objective and infer parameters
            {overrideParameters && ' (disabled — manual parameters active)'}
          </label>
        </div>

        {/* Manual parameters override */}
        <div className="bg-slate-900 rounded p-4 border border-slate-700">
          <div className="flex items-center gap-2 mb-3">
            <input
              type="checkbox"
              id="overrideParameters"
              checked={overrideParameters}
              onChange={e => setOverrideParameters(e.target.checked)}
              className="accent-emerald-600"
            />
            <label
              htmlFor="overrideParameters"
              className="text-sm text-slate-300 font-medium"
            >
              Provide parameters manually (skip LLM parameter inference — objective is still recorded for audit)
            </label>
          </div>

          {overrideParameters && (
            <>
              <div className="mb-3 text-xs text-slate-500">
                Select a specific mission type above first, then load an
                example for that type and edit the values. The LLM is
                disabled in this mode, so your values are sent exactly as
                written.
              </div>

              <div className="mb-3">
                <div className="flex items-center justify-between mb-1">
                  <label className="text-xs text-slate-400">Parameters (JSON)</label>
                  <button
                    type="button"
                    onClick={loadParameterExample}
                    disabled={!missionType}
                    className="text-xs text-emerald-400 hover:text-emerald-300 disabled:text-slate-600 disabled:cursor-not-allowed transition"
                  >
                    {missionType
                      ? `Load example for ${missionType}`
                      : 'Select a mission type above'}
                  </button>
                </div>
                <textarea
                  className="w-full h-56 bg-slate-950 border border-slate-700 rounded px-3 py-2 font-mono text-xs text-slate-200 focus:outline-none focus:border-emerald-500"
                  value={parametersJson}
                  onChange={e => setParametersJson(e.target.value)}
                  placeholder={
                    missionType
                      ? 'Click "Load example" to start from a working template'
                      : 'Select a specific mission type above first'
                  }
                  spellCheck={false}
                />
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-xs text-slate-400">
                    Constraints (JSON, optional — overrides server defaults)
                  </label>
                  <button
                    type="button"
                    onClick={loadConstraintExample}
                    className="text-xs text-emerald-400 hover:text-emerald-300 transition"
                  >
                    Load default example
                  </button>
                </div>
                <textarea
                  className="w-full h-32 bg-slate-950 border border-slate-700 rounded px-3 py-2 font-mono text-xs text-slate-200 focus:outline-none focus:border-emerald-500"
                  value={constraintsJson}
                  onChange={e => setConstraintsJson(e.target.value)}
                  placeholder={
                    '{ "max_altitude": 120, "geofence": { "min_x": -500, "max_x": 500, "min_y": -500, "max_y": 500 } }'
                  }
                  spellCheck={false}
                />
              </div>

              {parametersError && (
                <div className="mt-2 text-xs text-red-400 bg-red-900/30 border border-red-800 rounded px-2 py-1 whitespace-pre-wrap">
                  {parametersError}
                </div>
              )}
            </>
          )}
        </div>

        <div>
          <div className="flex items-center justify-between mb-1">
            <label className="block text-sm text-slate-400">
              Vehicles{' '}
              {selectedVehicles.length > 1 && `(${selectedVehicles.length} selected)`}
            </label>
            <button
              type="button"
              onClick={async () => {
                try {
                  const r = await axios.get('/sim/vehicles')
                  setVehicles(r.data.vehicles || [])
                } catch {
                  /* ignore */
                }
              }}
              className="text-xs text-slate-500 hover:text-emerald-400"
            >
              refresh
            </button>
          </div>
          {vehicles.length === 0 ? (
            <div className="flex items-center gap-3">
              <div className="text-xs text-slate-500">No vehicles available.</div>
              <button
                type="button"
                onClick={async () => {
                  try {
                    await axios.post('/sim/vehicles', { name: `quick-${Date.now()}` })
                    await refreshVehicles()
                  } catch (err: any) {
                    setError(err?.response?.data?.detail || 'Could not create vehicle')
                  }
                }}
                className="bg-slate-700 hover:bg-slate-600 px-3 py-1 rounded text-xs text-emerald-400 transition"
              >
                + Quick-create vehicle
              </button>
            </div>
          ) : (
            <div className="space-y-2">
              {vehicles.map(v => {
                const unhealthy =
                  v.battery < 15 || !v.gps_ok || !v.motor_ok || v.status === 'failed'
                const lowBattery = v.battery < 30 && !unhealthy
                const disabled = unhealthy
                const selected = selectedVehicles.includes(v.id)
                const baseColor = disabled
                  ? 'bg-red-900/40 border-red-700 text-red-200 cursor-not-allowed'
                  : selected
                  ? 'bg-emerald-700 border-emerald-500 text-white'
                  : 'bg-slate-700 border-slate-600 text-slate-300 hover:bg-slate-600'
                return (
                  <button
                    type="button"
                    key={v.id}
                    disabled={disabled}
                    onClick={() => !disabled && toggleVehicle(v.id)}
                    className={`w-full text-left px-3 py-2 rounded text-xs font-mono border transition ${baseColor}`}
                  >
                    <div className="flex items-center justify-between">
                      <span>{v.id}</span>
                      <span className="flex items-center gap-2">
                        <span
                          className={
                            v.battery < 15
                              ? 'text-red-300'
                              : lowBattery
                              ? 'text-amber-300'
                              : 'text-emerald-300'
                          }
                        >
                          {v.battery.toFixed(0)}%
                        </span>
                        <span className={v.gps_ok ? 'text-emerald-300' : 'text-red-300'}>G</span>
                        <span className={v.motor_ok ? 'text-emerald-300' : 'text-red-300'}>M</span>
                      </span>
                    </div>
                    <div className="text-[10px] text-slate-400 mt-0.5">
                      {v.status}
                      {disabled ? ' — not suitable for missions' : ''}
                      {lowBattery ? ' — low battery' : ''}
                    </div>
                  </button>
                )
              })}
            </div>
          )}
          {selectedVehicles.length === 0 && vehicles.length > 0 && (
            <div className="text-xs text-slate-500 mt-1">
              If none selected, the backend picks the first available vehicle.
            </div>
          )}
        </div>

        <div className="pt-2 flex gap-2">
          <button
            type="submit"
            disabled={busy || selectedVehicles.length === 0}
            className="bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium transition"
          >
            {busy ? 'Creating…' : 'Create Mission'}
          </button>
          <button
            type="button"
            onClick={() => nav('/missions')}
            className="bg-slate-700 hover:bg-slate-600 px-4 py-2 rounded text-sm font-medium transition"
          >
            Cancel
          </button>
        </div>
      </form>
    </div>
  )
}
