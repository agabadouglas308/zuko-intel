import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { useTranslation } from '../i18n/I18nProvider'
import LanguageSelector from '../i18n/LanguageSelector'
import {
  LayoutDashboard,
  Target,
  Plane,
  Users,
  Radar,
  ScrollText,
  ShieldCheck,
  Map as MapIcon,
  LogOut,
} from 'lucide-react'

// Nav items now carry translation keys, not literal labels.
const navItems = [
  { to: '/', key: 'nav.dashboard', icon: LayoutDashboard, end: true },
  { to: '/missions', key: 'nav.missions', icon: Target },
  { to: '/vehicles', key: 'nav.vehicles', icon: Plane },
  { to: '/fleet', key: 'nav.fleet', icon: Users },
  { to: '/threat-map', key: 'nav.threat_map', icon: MapIcon },
  { to: '/perception', key: 'nav.perception', icon: Radar },
  { to: '/decision-audit', key: 'nav.decision_audit', icon: ScrollText },
  { to: '/policies', key: 'nav.policies', icon: ShieldCheck },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const { t, direction } = useTranslation()
  const nav = useNavigate()

  const doLogout = () => {
    logout()
    nav('/login')
  }

  // RTL flip — flex-row-reverse keeps the sidebar on the "leading" edge
  // in both directions.
  const rowClass = direction === 'rtl' ? 'flex-row-reverse' : ''

  return (
    <div className={`app-shell flex h-screen ${rowClass}`}>
      <aside className="app-sidebar w-56 bg-slate-900 border-r border-slate-800 flex flex-col">
        <div className="p-4 border-b border-slate-800">
          <div className="text-xl font-bold text-emerald-400">ZukoIntel</div>
          <div className="text-xs text-slate-500 mt-1">
            {t('app.tagline')}
          </div>
        </div>

        <nav className="app-nav flex-1 p-2">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              title={t(item.key)}
              className={({ isActive }) =>
                `app-nav-link flex items-center gap-3 px-3 py-2 rounded mb-1 text-sm transition ${
                  isActive
                    ? 'bg-emerald-900/50 text-emerald-300'
                    : 'text-slate-400 hover:bg-slate-800 hover:text-slate-200'
                }`
              }
            >
              <item.icon size={16} />
              {t(item.key)}
            </NavLink>
          ))}
        </nav>

        <div className="p-4 border-t border-slate-800 space-y-3">
          <LanguageSelector />
          <div>
            <div className="text-sm text-slate-300 truncate">
              {user?.username}
            </div>
            <div className="text-xs text-slate-500 mb-3">
              {user?.role ? t(`role.${user.role}`) : ''}
            </div>
            <button
              onClick={doLogout}
              className="flex items-center gap-2 text-sm text-red-400 hover:text-red-300 transition"
            >
              <LogOut size={14} /> {t('auth.logout')}
            </button>
          </div>
        </div>
      </aside>

      <main className="app-main flex-1 overflow-auto p-8">
        <Outlet />
      </main>
    </div>
  )
}
