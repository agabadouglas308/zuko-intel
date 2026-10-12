/**
 * SSOCallback — landing page after the IdP redirects back.
 *
 * The backend issues its JWT, then redirects the browser to
 * /sso/callback?token=...&provider=...
 *
 * This page:
 *   1. Reads the token from the query string.
 *   2. Stores it in localStorage using the same key the login form
 *      uses ('token'), so auth context picks it up automatically.
 *   3. Navigates to / (dashboard).
 *
 * On error, shows a message and a link back to /login.
 *
 * Route registration: this page must be OUTSIDE the Protected
 * wrapper — the user has no session yet when they land here.
 */
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AlertCircle, Loader2 } from 'lucide-react'
import { useTranslation } from '../i18n/I18nProvider'

export default function SSOCallback() {
  const { t } = useTranslation()
  const [params] = useSearchParams()
  const nav = useNavigate()
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const token = params.get('token')
    const err = params.get('error')

    if (err) {
      setError(err)
      return
    }
    if (!token) {
      setError(t('auth.sso.callback.missing_token'))
      return
    }

    localStorage.setItem('token', token)
    // Give the auth context a tick to notice the token, then send
    // the user to the dashboard.
    const id = setTimeout(() => nav('/', { replace: true }), 100)
    return () => clearTimeout(id)
  }, [params, nav, t])

  if (error) {
    return (
      <div className="min-h-screen bg-slate-950 flex items-center justify-center p-8">
        <div className="max-w-md w-full bg-slate-900 border border-red-900/60 rounded-lg p-6 space-y-4">
          <div className="flex items-center gap-3">
            <AlertCircle size={20} className="text-red-400" />
            <h1 className="text-lg font-semibold text-red-300">
              {t('auth.sso.callback.failed')}
            </h1>
          </div>
          <p className="text-sm text-slate-400 break-words">{error}</p>
          <Link
            to="/login"
            className="inline-block bg-emerald-600 hover:bg-emerald-500 text-white text-sm px-4 py-2 rounded transition"
          >
            {t('auth.sso.callback.retry')}
          </Link>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center">
      <div className="flex items-center gap-3 text-slate-400">
        <Loader2 size={20} className="animate-spin" />
        <span className="text-sm">{t('auth.sso.callback.finishing')}</span>
      </div>
    </div>
  )
}
