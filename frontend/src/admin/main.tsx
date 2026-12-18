import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../index.css'
import { SettingsProvider } from '../utils/settings'
import AdminApp from './AdminApp'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <SettingsProvider>
      <AdminApp />
    </SettingsProvider>
  </StrictMode>,
)
