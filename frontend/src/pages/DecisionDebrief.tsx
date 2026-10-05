import { useEffect, useState } from 'react'
import { useParams, Link } from 'react-router-dom'
import axios from '../api'

interface DecisionNode {
  id: string
  decision_id: string
  sequence: number
  mission_id: string | null
  perception_event_id: string | null
  node_type: string
  timestamp: string | null
  actor: string | null
  summary: string | null
  payload: any
}

interface DecisionChain {
  decision_id: string
  mission_id: string | null
  perception_event_id: string | null
  node_count: number
  closed: boolean
  nodes: DecisionNode[]
}

const NODE_STYLES: Record<string, { color: string; icon: string; label: string }> = {
  perception: { color: 'bg-blue-900/60 border-blue-600 text-blue-200',       icon: '◉', label: 'Detection' },
  assessment: { color: 'bg-purple-900/60 border-purple-600 text-purple-200', icon: '◆', label: 'Assessment' },
  policy:     { color: 'bg-amber-900/60 border-amber-600 text-amber-200',    icon: '⚖', label: 'Policy' },
  plan:       { color: 'bg-cyan-900/60 border-cyan-600 text-cyan-200',       icon: '⌗', label: 'Plan' },
  pcs:        { color: 'bg-emerald-900/60 border-emerald-600 text-emerald-200', icon: '✓', label: 'PCS' },
  approval:   { color: 'bg-indigo-900/60 border-indigo-600 text-indigo-200', icon: '✍', label: 'Approval' },
  execution:  { color: 'bg-orange-900/60 border-orange-600 text-orange-200', icon: '▶', label: 'Execution' },
  outcome:    { color: 'bg-slate-700 border-slate-500 text-slate-100',       icon: '◼', label: 'Outcome' },
}

export default function DecisionDebrief() {
  const { decisionId } = useParams<{ decisionId: string }>()
  const [chain, setChain] = useState<DecisionChain | null>(null)
  const [error, setError] = useState('')
  const [expanded, setExpanded] = useState<Record<number, boolean>>({})

  useEffect(() => {
    if (!decisionId) return
    axios.get(`/decision-audit/chains/${decisionId}`)
      .then(r => {
        if (r.data && Array.isArray(r.data.nodes)) {
          setChain(r.data)
        } else {
          setError('Unexpected response shape from /decision-audit')
        }
      })
      .catch(e => setError(e?.response?.data?.detail || 'Chain not found'))
  }, [decisionId])

  const toggle = (seq: number) => {
    setExpanded(prev => ({ ...prev, [seq]: !prev[seq] }))
  }

  if (error) {
    return (
      <div className="space-y-4">
        <Link to="/decision-audit" className="text-slate-500 hover:text-slate-300 text-sm">
          ← Decision chains
        </Link>
        <div className="bg-red-900/40 border border-red-800 text-red-300 px-4 py-2 rounded text-sm">
          {error}
        </div>
      </div>
    )
  }

  if (!chain) {
    return <div className="text-slate-400">Loading decision chain…</div>
  }

  return (
    <div className="space-y-4 max-w-5xl">
      <div>
        <Link to="/decision-audit" className="text-slate-500 hover:text-slate-300 text-sm">
          ← Decision chains
        </Link>
        <div className="flex items-start justify-between mt-1">
          <div>
            <h1 className="text-2xl font-bold text-emerald-400">
              Decision chain {chain.decision_id.slice(0, 8)}
            </h1>
            <div className="text-slate-400 text-sm font-mono">{chain.decision_id}</div>
          </div>
          <div className="flex gap-2">
            <span className={`px-3 py-1 rounded text-xs font-medium ${
              chain.closed
                ? 'bg-emerald-800/50 text-emerald-200'
                : 'bg-amber-900/50 text-amber-200'
            }`}>
              {chain.closed ? 'Closed' : 'Open'}
            </span>
            <span className="px-3 py-1 rounded text-xs bg-slate-700 text-slate-200">
              {chain.node_count} nodes
            </span>
          </div>
        </div>
      </div>

      {/* Correlations */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {chain.mission_id && (
          <div className="bg-slate-800 rounded p-3">
            <div className="text-slate-500 text-xs">Linked mission</div>
            <Link
              to={`/missions/${chain.mission_id}`}
              className="font-mono text-sm text-emerald-400 hover:text-emerald-300"
            >
              {chain.mission_id}
            </Link>
          </div>
        )}
        {chain.perception_event_id && (
          <div className="bg-slate-800 rounded p-3">
            <div className="text-slate-500 text-xs">Triggered by event</div>
            <div className="font-mono text-sm text-slate-300">
              {chain.perception_event_id}
            </div>
          </div>
        )}
      </div>

      {/* Timeline */}
      <div className="bg-slate-800 rounded p-4">
        <h2 className="text-lg font-medium text-emerald-400 mb-4">Reasoning timeline</h2>

        <div className="relative">
          {chain.nodes.map((node, idx) => {
            const style = NODE_STYLES[node.node_type] || NODE_STYLES.outcome
            const isLast = idx === chain.nodes.length - 1
            const isExpanded = !!expanded[node.sequence]
            return (
              <div key={node.id} className="flex gap-4 pb-6 relative">
                {/* Vertical connector */}
                {!isLast && (
                  <div className="absolute left-5 top-10 bottom-0 w-px bg-slate-700" />
                )}

                {/* Node marker */}
                <div className={`shrink-0 w-10 h-10 rounded-full border-2 flex items-center justify-center z-10 ${style.color}`}>
                  <span className="text-lg leading-none">{style.icon}</span>
                </div>

                {/* Node content */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-baseline gap-2 flex-wrap">
                    <span className={`px-2 py-0.5 rounded text-[10px] font-medium uppercase tracking-wide ${style.color}`}>
                      {style.label}
                    </span>
                    <span className="text-slate-500 text-xs font-mono">
                      seq {node.sequence}
                    </span>
                    {node.timestamp && (
                      <span className="text-slate-500 text-xs">
                        {node.timestamp.slice(11, 19)}
                      </span>
                    )}
                    {node.actor && node.actor !== 'system' && (
                      <span className="text-slate-400 text-xs">
                        by {node.actor}
                      </span>
                    )}
                  </div>

                  <div className="mt-1 text-slate-200 text-sm">
                    {node.summary || '(no summary)'}
                  </div>

                  <button
                    onClick={() => toggle(node.sequence)}
                    className="text-xs text-slate-500 hover:text-emerald-400 mt-1"
                  >
                    {isExpanded ? 'Hide details' : 'Show details'}
                  </button>

                  {isExpanded && (
                    <pre className="mt-2 bg-slate-900 rounded p-3 text-[11px] text-slate-300 overflow-auto max-h-64">
                      {JSON.stringify(node.payload, null, 2)}
                    </pre>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {/* What this proves */}
      <div className="bg-slate-800/50 rounded p-4 border border-slate-700">
        <div className="text-slate-400 text-xs leading-relaxed">
          <strong className="text-slate-300">What this chain proves:</strong>{' '}
          Every consequential action ZukoIntel takes is reconstructible from
          its originating sensor reading through to its outcome, with each
          decision validated, attributed, and timestamped. A defence
          customer, a regulator, or a court can answer
          &ldquo;why did this happen?&rdquo; in one page.
        </div>
      </div>
    </div>
  )
}
