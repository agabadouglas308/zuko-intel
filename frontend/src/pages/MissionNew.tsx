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

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const payload: any = {
        name,
        objective,
        use_llm: useLlm,
      }
      if (missionType) payload.mission_type = missionType
      if (selectedVehicles.length > 0) payload.vehicle_ids = selectedVehicles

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
            Objective * <span className="text-xs text-slate-500">(natural language)</span>
          </label>
          <textarea
            className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 focus:outline-none focus:border-emerald-500 h-24"
            value={objective}
            onChange={e => setObjective(e.target.value)}
            required
            minLength={3}
            placeholder="e.g. Inspect a point 30 meters north at 10 meters altitude"
          />
        </div>

        <div>
          <label className="block text-sm mb-1 text-slate-400">Mission type (optional)</label>
          <select
            className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 focus:outline-none focus:border-emerald-500"
            value={missionType}
            onChange={e => setMissionType(e.target.value)}
          >
            <option value="">Auto (use LLM to infer)</option>
            <option value="inspect">inspect</option>
            <option value="patrol">patrol</option>
            <option value="search">search</option>
            <option value="deliver">deliver</option>
            <option value="perimeter">perimeter</option>
            <option value="grid_scan">grid_scan</option>
            <option value="waypoint_list">waypoint_list</option>
            <option value="survey">survey</option>
            <option value="response">response</option>
            <option value="custom">custom</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          <input
            type="checkbox"
            id="useLlm"
            checked={useLlm}
            onChange={e => setUseLlm(e.target.checked)}
            className="accent-emerald-600"
          />
          <label htmlFor="useLlm" className="text-sm text-slate-300">
            Use LLM advisor to interpret objective (recommended)
          </label>
        </div>

        <div>
                    <div className="flex items-center justify-between mb-1">
            <label className="block text-sm text-slate-400">
              Vehicles {selectedVehicles.length > 1 && `(${selectedVehicles.length} selected)`}
            </label>
            <button
              type="button"
              onClick={async () => {
                try {
                  const r = await axios.get('/sim/vehicles')
                  setVehicles(r.data.vehicles || [])
                } catch { /* ignore */ }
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
