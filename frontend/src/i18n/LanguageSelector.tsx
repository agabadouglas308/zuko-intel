/**
 * LanguageSelector — dropdown to switch the active locale.
 *
 * Reads the available locales from the i18n context and writes the
 * choice back through setLocale (which persists to localStorage).
 */
import { Globe } from 'lucide-react'
import { useTranslation } from './I18nProvider'

export default function LanguageSelector() {
  const { locale, setLocale, availableLocales } = useTranslation()

  if (availableLocales.length === 0) return null

  return (
    <div className="flex items-center gap-1.5 text-xs">
      <Globe size={14} className="text-slate-500" />
      <select
        value={locale}
        onChange={(e) => setLocale(e.target.value)}
        className="bg-slate-900 border border-slate-700 text-slate-300 rounded px-2 py-1 text-xs hover:border-slate-600 focus:border-emerald-500 focus:outline-none"
        aria-label="Select language"
      >
        {availableLocales.map((l) => (
          <option key={l.code} value={l.code}>
            {l.language}
          </option>
        ))}
      </select>
    </div>
  )
}
