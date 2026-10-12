import { useEffect, useState } from 'react'
import { Building2 } from 'lucide-react'
import { listSSOProviders, ssoStartUrl, type SSOProvider } from '../auth/sso'
import { useTranslation } from './I18nProvider'

export default function SSOButton({ email }: { email?: string }) {
  const { t } = useTranslation()
  const [providers, setProviders] = useState<SSOProvider[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let mounted = true
    console.log('[SSOButton] fetching providers...')
    listSSOProviders()
      .then((p) => {
        console.log('[SSOButton] got', p.length, 'providers:', p)
        if (mounted) {
          setProviders(p)
          setLoading(false)
        }
      })
      .catch((e) => {
        console.error('[SSOButton] fetch failed:', e)
        if (mounted) {
          setError(String(e))
          setLoading(false)
        }
      })
    return () => {
      mounted = false
    }
  }, [])

  // Debug block — shows what the component knows, even when there's
  // nothing to render. Remove once we know the button works.
  if (loading) {
    return (
      <div className="mt-4 text-xs text-slate-500 text-center">
        [SSO] loading providers…
      </div>
    )
  }

  if (error) {
    return (
      <div className="mt-4 text-xs text-red-400 text-center">
        [SSO] error: {error}
      </div>
    )
  }

  if (providers.length === 0) {
    return (
      <div className="mt-4 text-xs text-slate-500 text-center">
        [SSO] no providers configured
      </div>
    )
  }

  const go = (id: string) => {
    window.location.href = ssoStartUrl(id, email)
  }

  return (
    <div className="mt-4 space-y-3">
      <div className="flex items-center gap-3 text-xs text-slate-500">
        <div className="flex-1 border-t border-slate-700" />
        <span>{t('auth.sso.or')}</span>
        <div className="flex-1 border-t border-slate-700" />
      </div>
      {providers.map((p) => (
        <button
          key={p.id}
          type="button"
          onClick={() => go(p.id)}
          className="w-full flex items-center justify-center gap-2 bg-slate-800 hover:bg-slate-750 border border-slate-700 hover:border-slate-600 text-slate-200 py-2.5 rounded text-sm transition"
        >
          <Building2 size={16} />
          {t('auth.sso.sign_in_with', { provider: p.display_name })}
        </button>
      ))}
    </div>
  )
}
