import { useState, FormEvent, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import axios from '../api'

interface Vehicle {
  vehicle_id: string
  name: string
  status: string
}

export default function MissionNew() {
  const nav = useNavigate()
  const [name, setName] = useState('')
  const [objective, setObjective] = useState('')
  const [missionType, setMissionType] = useState('')
  const [useLlm, setUseLlm] = useState(true)
  const [selectedVehicles, setSelectedVehicles] = useState<string[]>([])
  const [vehicles, setVehicles] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    axios.get('/sim/vehicles').then(r => setVehicles(r.data.vehicles || [])).catch(() => {})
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
                    const r = await axios.get('/sim/vehicles')
                    setVehicles(r.data.vehicles || [])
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
            <div className="flex flex-wrap gap-2">
              {vehicles.map(vid => (
                <button
                  type="button"
                  key={vid}
                  onClick={() => toggleVehicle(vid)}
                  className={`px-3 py-1 rounded text-xs font-mono transition ${
                    selectedVehicles.includes(vid)
                      ? 'bg-emerald-700 text-white'
                      : 'bg-slate-700 text-slate-300 hover:bg-slate-600'
                  }`}
                >
                  {vid}
                </button>
              ))}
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
            disabled={busy}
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
