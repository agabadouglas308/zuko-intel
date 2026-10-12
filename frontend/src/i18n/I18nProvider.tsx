/**
 * I18nProvider — locale context for the frontend.
 *
 * Responsibilities:
 *   - Load the user's preferred locale from localStorage (or default).
 *   - Fetch the English fallback catalog + the requested catalog.
 *   - Set document.documentElement.dir/lang for the current locale.
 *   - Provide a `t(key, params)` translation function.
 *   - Expose a `setLocale` to change the active locale.
 *
 * The backend serves the catalogs at /i18n/locales and /i18n/locales/{code}.
 * Those endpoints are public so the login page can translate before auth.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from 'react'
import axios from '../api'

const STORAGE_KEY = 'zukointel.locale'
const FALLBACK_LOCALE = 'en'

export interface LocaleInfo {
  code: string
  language: string
  direction: 'ltr' | 'rtl'
  is_rtl: boolean
}

interface I18nContextValue {
  locale: string
  direction: 'ltr' | 'rtl'
  t: (key: string, params?: Record<string, any>) => string
  setLocale: (locale: string) => void
  availableLocales: LocaleInfo[]
  isLoading: boolean
  error: string | null
}

const I18nContext = createContext<I18nContextValue | null>(null)

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<string>(
    () => localStorage.getItem(STORAGE_KEY) || FALLBACK_LOCALE
  )
  const [direction, setDirection] = useState<'ltr' | 'rtl'>('ltr')
  const [catalog, setCatalog] = useState<Record<string, string>>({})
  const [englishCatalog, setEnglishCatalog] = useState<Record<string, string>>({})
  const [availableLocales, setAvailableLocales] = useState<LocaleInfo[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  // Fetch the list of available locales once.
  useEffect(() => {
    axios
      .get('/i18n/locales')
      .then((r) => setAvailableLocales(r.data.locales || []))
      .catch(() => {
        /* non-fatal */
      })
  }, [])

  // Fetch the English fallback catalog once.
  useEffect(() => {
    axios
      .get('/i18n/locales/en')
      .then((r) => setEnglishCatalog(r.data.strings || {}))
      .catch(() => {
        /* non-fatal */
      })
  }, [])

  // Fetch the active catalog whenever the locale changes.
  useEffect(() => {
    setIsLoading(true)
    setError(null)
    axios
      .get(`/i18n/locales/${locale}`)
      .then((r) => {
        const strings: Record<string, any> = r.data.strings || {}
        setCatalog(strings as Record<string, string>)
        const meta = strings._meta || {}
        const dir: 'ltr' | 'rtl' = meta.direction === 'rtl' ? 'rtl' : 'ltr'
        setDirection(dir)
        // Side-effect: set document direction so browsers handle text
        // alignment and some flow automatically.
        document.documentElement.dir = dir
        document.documentElement.lang = locale
      })
      .catch(() => {
        setError(`Failed to load locale '${locale}'. Falling back to English.`)
        if (locale !== FALLBACK_LOCALE) {
          localStorage.setItem(STORAGE_KEY, FALLBACK_LOCALE)
          setLocaleState(FALLBACK_LOCALE)
        }
      })
      .finally(() => setIsLoading(false))
  }, [locale])

  const setLocale = useCallback(
    (next: string) => {
      if (next === locale) return
      localStorage.setItem(STORAGE_KEY, next)
      setLocaleState(next)
    },
    [locale]
  )

  const t = useCallback(
    (key: string, params?: Record<string, any>) => {
      // Look in the active catalog first, then fall back to English.
      let template = catalog[key]
      if (template === undefined) template = englishCatalog[key]
      if (template === undefined) return `[missing:${key}]`
      if (!params) return template
      let out = template
      for (const [k, v] of Object.entries(params)) {
        out = out.split(`{${k}}`).join(String(v))
      }
      return out
    },
    [catalog, englishCatalog]
  )

  const value: I18nContextValue = useMemo(
    () => ({
      locale,
      direction,
      t,
      setLocale,
      availableLocales,
      isLoading,
      error,
    }),
    [locale, direction, t, setLocale, availableLocales, isLoading, error]
  )

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useTranslation(): I18nContextValue {
  const ctx = useContext(I18nContext)
  if (!ctx) {
    throw new Error('useTranslation must be used within an I18nProvider')
  }
  return ctx
}
