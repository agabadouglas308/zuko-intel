import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import SSOButton from '../i18n/SSOButton'

export default function Login() {
  const { login } = useAuth()
  const nav = useNavigate()
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      await login(username, password)
      nav('/')
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Login failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center">
      <form onSubmit={submit} className="bg-slate-800 p-8 rounded-lg shadow-xl w-96">
        <h1 className="text-2xl font-bold mb-6 text-center text-emerald-400">ZukoIntel</h1>
        {error && <div className="bg-red-900/50 text-red-300 p-2 rounded mb-4 text-sm">{error}</div>}
        <label className="block text-sm mb-1 text-slate-400">Username</label>
        <input
          className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 mb-4 focus:outline-none focus:border-emerald-500"
          value={username}
          onChange={e => setUsername(e.target.value)}
          autoFocus
        />
        <label className="block text-sm mb-1 text-slate-400">Password</label>
        <input
          type="password"
          className="w-full bg-slate-900 border border-slate-700 rounded px-3 py-2 mb-6 focus:outline-none focus:border-emerald-500"
          value={password}
          onChange={e => setPassword(e.target.value)}
        />
        <button
          disabled={busy}
          className="w-full bg-emerald-600 hover:bg-emerald-500 disabled:bg-slate-700 py-2 rounded font-medium transition"
        >
          {busy ? 'Signing in...' : 'Sign in'}
        </button>
              <SSOButton email={typeof username !== 'undefined' ? username : undefined} />
        </form>
    </div>
  )
}
