import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import axios from '../api'
import { useAuth } from '../auth'

interface PolicyVersionEntry {
  version: number
  config: any
  reason: string | null
  created_by: string | null
  created_at: string | null
}

const TIER_LABELS: Record<number, string> = {
  0: 'Observe',
  1: 'Report',
  2: 'Track / Follow',
  3: 'Warn / Hail',
  4: 'Contain',
  5: 'Non-Kinetic Intercept',
  6: 'Kinetic Intercept',
  7: 'Disengage / RTB',
}

export default function PolicyDetail() {
  const { name } = useParams<{ name: string }>()
  const { user } = useAuth()
  const [versions, setVersions] = useState<PolicyVersionEntry[]>([])
  const [current, setCurrent] = useState<PolicyVersionEntry | null>(null)
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [editing, setEditing] = useState(false)
  const [editConfig, setEditConfig] = useState('')
  const [editReason, setEditReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')

  const canEdit = user?.role === 'admin'

  const load = () => {
    if (!name) return
    setLoading(true)
    Promise.all([
      axios.get(`/policy/${name}/versions`),
      axios.get(`/policy/${name}`),
    ])
      .then(([vRes, cRes]) => {
        const vs: PolicyVersionEntry[] = Array.isArray(vRes.data?.versions) ? vRes.data.versions : []
        setVersions(vs)
        setCurrent({ version: 0, config: cRes.data?.config || {}, reason: null, created_by: null, created_at: null })
        setSelectedVersion(vs.length > 0 ? vs[0].version : null)
        setError('')
      })
      .catch(e => setError(e?.response?.data?.detail || 'Policy not found'))
      .finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [name])

  const viewVersion = (version: number) => {
    if (!name) return
    axios.get(`/policy/${name}/versions/${version}`)
      .then(r => {
        setCurrent({
          version,
          config: r.data?.config || {},
          reason: null,
          created_by: null,
          created_at: null,
        })
        setSelectedVersion(version)
      })
      .catch(e => setError(e?.response?.data?.detail || 'Version not found'))
  }

  const startEdit = () => {
    if (!current) return
    setEditConfig(JSON.stringify(current.config, null, 2))
    setEditReason('')
    setSaveError('')
    setEditing(true)
  }

  const submitEdit = async () => {
    if (!name) return
    let parsed
    try {
      parsed = JSON.parse(editConfig)
    } catch (e: any) {
      setSaveError(`Invalid JSON: ${e.message}`)
      return
    }
    if (editReason.trim().length < 3) {
      setSaveError('A reason of at least 3 characters is required')
      return
    }
    setSaving(true)
    setSaveError('')
    try {
      await axios.put(`/policy/${name}`, { config: parsed, reason: editReason.trim() })
      setEditing(false)
      load()
    } catch (e: any) {
      setSaveError(e?.response?.data?.detail || 'Save failed')
    } finally {
      setSaving(false)
    }
  }

  if (error) {
    return (
      <div className="space-y-4">
        <Link to="/policies" className="text-slate-500 hover:text-slate-300 text-sm">← Policies</Link>
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">{error}</div>
      </div>
    )
  }

  if (loading || !current) {
    return <div className="text-slate-400">Loading policy…</div>
  }

  const cfg = current.config || {}
  const threatMap = cfg.threat_to_tier || {}
  const prohibitions = cfg.immutable_prohibitions || []

  return (
    <div className="space-y-6 max-w-5xl">
      <div>
        <Link to="/policies" className="text-slate-500 hover:text-slate-300 text-sm">← Policies</Link>
        <div className="flex items-start justify-between mt-1">
          <div>
            <h1 className="text-3xl font-bold text-emerald-400">{cfg.name || name}</h1>
            <div className="font-mono text-slate-500 text-sm mt-1">{name}</div>
          </div>
          <div className="flex items-center gap-2">
            <span className="px-3 py-1 rounded text-sm bg-slate-700 text-slate-200">
              {current.version > 0 ? `Viewing v${current.version}` : `v${versions[0]?.version ?? 1}`}
            </span>
            {canEdit && current.version === versions[0]?.version && (
              <button
                onClick={startEdit}
                className="bg-emerald-600 hover:bg-emerald-500 px-4 py-2 rounded text-sm font-medium transition"
              >
                Edit (new version)
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Config summary */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-slate-800 rounded p-4">
          <h2 className="text-lg font-medium text-emerald-400 mb-3">Threat → Response tier</h2>
          <div className="space-y-1">
            {Object.entries(threatMap).map(([level, tier]) => (
              <div key={level} className="flex items-center justify-between text-sm bg-slate-900 rounded px-3 py-2">
                <span className="text-slate-300 capitalize">{level}</span>
                <span className="text-slate-400 text-xs">
                  tier {tier as number} — {TIER_LABELS[tier as number] || '?'}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="space-y-4">
          <div className="bg-slate-800 rounded p-4">
            <h2 className="text-lg font-medium text-emerald-400 mb-3">Limits</h2>
            <div className="space-y-1 text-sm">
              <div className="flex items-center justify-between bg-slate-900 rounded px-3 py-2">
                <span className="text-slate-400">Max authorized tier</span>
                <span className="text-slate-200">
                  {cfg.max_authorized_tier ?? '—'}
                  {' — '}
                  {TIER_LABELS[cfg.max_authorized_tier] || ''}
                </span>
              </div>
              <div className="flex items-center justify-between bg-slate-900 rounded px-3 py-2">
                <span className="text-slate-400">Standing auth ceiling</span>
                <span className="text-slate-200">{cfg.standing_authorized_up_to ?? '—'}</span>
              </div>
            </div>
          </div>

          <div className="bg-slate-800 rounded p-4">
            <h2 className="text-lg font-medium text-emerald-400 mb-3">Immutable prohibitions</h2>
            {prohibitions.length === 0 ? (
              <div className="text-slate-500 text-sm">None</div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {prohibitions.map((p: string) => (
                  <span key={p} className="bg-red-900/40 border border-red-800 text-red-300 px-2 py-1 rounded text-xs font-mono">
                    {p}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Version history */}
      <div className="bg-slate-800 rounded p-4">
        <h2 className="text-lg font-medium text-emerald-400 mb-3">
          Version history ({versions.length})
        </h2>
        <div className="space-y-1">
          {versions.map(v => (
            <button
              key={v.version}
              onClick={() => viewVersion(v.version)}
              className={`w-full text-left rounded px-3 py-2 text-sm transition ${
                selectedVersion === v.version
                  ? 'bg-emerald-900/50 border border-emerald-700'
                  : 'bg-slate-900 hover:bg-slate-750/50'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-slate-200">
                  v{v.version}
                  {v.version === versions[0].version && (
                    <span className="ml-2 text-xs text-emerald-400">current</span>
                  )}
                </span>
                <span className="text-xs text-slate-500">
                  {v.created_at ? new Date(v.created_at).toLocaleString() : ''}
                </span>
              </div>
              <div className="text-xs text-slate-400 mt-0.5">
                {v.reason || '(no reason)'}
                {v.created_by && v.created_by !== 'system' && (
                  <span className="text-slate-500"> — by {v.created_by}</span>
                )}
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Edit modal */}
      {editing && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4">
          <div className="bg-slate-800 rounded-lg max-w-3xl w-full max-h-[90vh] flex flex-col">
            <div className="p-4 border-b border-slate-700">
              <h3 className="text-lg font-medium text-emerald-400">
                Edit policy '{name}' (creates version {(versions[0]?.version ?? 0) + 1})
              </h3>
            </div>
            <div className="p-4 space-y-3 overflow-auto flex-1">
              <div>
                <label className="block text-sm mb-1 text-slate-400">Config (JSON)</label>
                <textarea
                  value={editConfig}
                  onChange={e => setEditConfig(e.target.value)}
                  className="w-full h-72 bg-slate-900 border border-slate-700 rounded px-3 py-2 font-mono text-xs focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div>
                <label className="block text-sm mb-1 text-slate-400">
                  Reason for change (required, auditable)
                </label>
                <input
                  value={editReason}
                  onChange={e => setEditReason(e.target.value)}
                  placeholder="e.g. Raised hostile ceiling after site review"
                  className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 text-sm focus:outline-none focus:border-emerald-500"
                />
              </div>
              {saveError && (
                <div className="bg-red-900/40 border border-red-800 text-red-300 px-3 py-2 rounded text-xs">
                  {saveError}
                </div>
              )}
            </div>
            <div className="p-4 border-t border-slate-700 flex justify-end gap-2">
              <button
                onClick={() => setEditing(false)}
                className="bg-slate-700 hover:bg-slate-600 px-4 py-2 rounded text-sm"
              >
                Cancel
              </button>
              <button
                onClick={submitEdit}
                disabled={saving}
                className="bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 px-4 py-2 rounded text-sm font-medium"
              >
                {saving ? 'Saving…' : 'Save as new version'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
