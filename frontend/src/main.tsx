import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import './api'  // MUST be imported before App so interceptors are installed first
import App from './App.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
