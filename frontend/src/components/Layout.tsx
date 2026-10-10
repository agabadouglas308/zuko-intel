import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { LayoutDashboard, Target, Plane, Users, Radar, ScrollText, ShieldCheck, Map as MapIcon, LogOut } from 'lucide-react'

const navItems = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/missions', label: 'Missions', icon: Target },
  { to: '/vehicles', label: 'Vehicles', icon: Plane },
  { to: '/fleet', label: 'Fleet', icon: Users },
  { to: '/threat-map', label: 'Threat Map', icon: MapIcon },
  { to: '/perception', label: 'Perception', icon: Radar },
  { to: '/decision-audit', label: 'Decision Audit', icon: ScrollText },
  { to: '/policies', label: 'Policies', icon: ShieldCheck },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const nav = useNavigate()

  const doLogout = () => {
    logout()
    nav('/login')
  }

  return (
    <div className="flex h-screen">
      <aside className="w-56 bg-slate-900 border-r border-slate-800 flex flex-col">
        <div className="p-4 border-b border-slate-800">
          <div className="text-xl font-bold text-emerald-400">ZukoIntel</div>
          <div className="text-xs text-slate-500 mt-1">Mission Control</div>
        </div>
        <nav className="flex-1 p-2">
          {navItems.map(item => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3 py-2 rounded mb-1 text-sm transition ${
                  isActive ? 'bg-emerald-900/50 text-emerald-300' : 'text-slate-400 hover:bg-slate-800 hover:text-slate-200'
                }`
              }
            >
              <item.icon size={16} />
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="p-4 border-t border-slate-800">
          <div className="text-sm text-slate-300 truncate">{user?.username}</div>
          <div className="text-xs text-slate-500 mb-3">{user?.role}</div>
          <button
            onClick={doLogout}
            className="flex items-center gap-2 text-sm text-red-400 hover:text-red-300 transition"
          >
            <LogOut size={14} /> Sign out
          </button>
        </div>
      </aside>
      <main className="flex-1 overflow-auto p-8">
        <Outlet />
      </main>
    </div>
  )
}
