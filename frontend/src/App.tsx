import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth'
import Layout from './components/Layout'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Missions from './pages/Missions'
import MissionDetail from './pages/MissionDetail'
import MissionNew from './pages/MissionNew'
import MissionDebrief from './pages/MissionDebrief'
import DecisionChains from './pages/DecisionChains'
import DecisionDebrief from './pages/DecisionDebrief'
import Vehicles from './pages/Vehicles'

function Protected({ children }: { children: React.ReactNode }) {
  const { token, loading } = useAuth()
  if (loading) return <div className="p-8 text-slate-400">Loading…</div>
  if (!token) return <Navigate to="/login" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route element={<Protected><Layout /></Protected>}>
            <Route index element={<Dashboard />} />
            <Route path="/missions" element={<Missions />} />
            <Route path="/missions/new" element={<MissionNew />} />
            <Route path="/missions/:id" element={<MissionDetail />} />
            <Route path="/missions/:id/debrief" element={<MissionDebrief />} />
            <Route path="/vehicles" element={<Vehicles />} />
            <Route path="/decision-audit" element={<DecisionChains />} />
            <Route path="/decision-audit/:decisionId" element={<DecisionDebrief />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  )
}
