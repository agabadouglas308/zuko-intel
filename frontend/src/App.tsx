import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import { I18nProvider } from './i18n/I18nProvider'
import Layout from './components/Layout'
import Login from './pages/Login'
import SSOCallback from './pages/SSOCallback'
import Dashboard from './pages/Dashboard'
import Missions from './pages/Missions'
import MissionDetail from './pages/MissionDetail'
import MissionNew from './pages/MissionNew'
import MissionDebrief from './pages/MissionDebrief'
import DecisionChains from './pages/DecisionChains'
import DecisionDebrief from './pages/DecisionDebrief'
import PoliciesList from './pages/PoliciesList'
import PolicyDetail from './pages/PolicyDetail'
import Vehicles from './pages/Vehicles'
import Fleet from './pages/Fleet'
import ThreatMap from './pages/ThreatMap'
import Perception from './pages/Perception'
import PerceptionDetail from './pages/PerceptionDetail'

function Protected({ children }: { children: React.ReactNode }) {
  const { token, loading } = useAuth()
  if (loading) return <div className="p-8 text-slate-400">Loading…</div>
  if (!token) return <Navigate to="/login" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <I18nProvider>
      <AuthProvider>
        <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/sso/callback" element={<SSOCallback />} />
          <Route element={<Protected><Layout /></Protected>}>
            <Route index element={<Dashboard />} />
            <Route path="/missions" element={<Missions />} />
            <Route path="/missions/new" element={<MissionNew />} />
            <Route path="/missions/:id" element={<MissionDetail />} />
            <Route path="/missions/:id/debrief" element={<MissionDebrief />} />
            <Route path="/vehicles" element={<Vehicles />} />
            <Route path="/fleet" element={<Fleet />} />
            <Route path="/threat-map" element={<ThreatMap />} />
            <Route path="/perception" element={<Perception />} />
            <Route path="/perception/:id" element={<PerceptionDetail />} />
            <Route path="/decision-audit" element={<DecisionChains />} />
            <Route path="/decision-audit/:decisionId" element={<DecisionDebrief />} />
            <Route path="/policies" element={<PoliciesList />} />
            <Route path="/policies/:name" element={<PolicyDetail />} />
          </Route>
        </Routes>
        </BrowserRouter>
      </AuthProvider>
    </I18nProvider>
  )
}
