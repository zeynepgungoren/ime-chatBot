import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

/** Erişilebilirlik ve tema ayarları: tarayıcıda saklanır, <html> sınıflarıyla uygulanır. */
export type Settings = {
  fontSize: 'normal' | 'large' | 'xlarge'
  theme: 'light' | 'dark'
  highContrast: boolean
  easyFont: boolean
  wideLines: boolean
  highlightLinks: boolean
  reduceMotion: boolean
  readAloud: boolean
}

const KEY = 'ime-a11y'

function systemTheme(): Settings['theme'] {
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export const DEFAULTS: Settings = {
  fontSize: 'normal',
  theme: 'light',
  highContrast: false,
  easyFont: false,
  wideLines: false,
  highlightLinks: false,
  reduceMotion: false,
  readAloud: false,
}

function load(): Settings {
  const base = { ...DEFAULTS, theme: systemTheme() }
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || 'null')
    return saved && typeof saved === 'object' ? { ...base, ...saved } : base
  } catch {
    return base
  }
}

type Ctx = {
  settings: Settings
  update: (patch: Partial<Settings>) => void
  reset: () => void
}

const SettingsContext = createContext<Ctx | null>(null)

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<Settings>(load)

  useEffect(() => {
    const c = document.documentElement.classList
    c.toggle('dark', settings.theme === 'dark')
    c.toggle('hc', settings.highContrast)
    c.toggle('text-lg-ui', settings.fontSize === 'large')
    c.toggle('text-xl-ui', settings.fontSize === 'xlarge')
    c.toggle('easy-font', settings.easyFont)
    c.toggle('wide-lines', settings.wideLines)
    c.toggle('hl-links', settings.highlightLinks)
    c.toggle('no-motion', settings.reduceMotion)
    try {
      localStorage.setItem(KEY, JSON.stringify(settings))
    } catch {
      /* depolama kapalı: ayar yalnızca bu oturumda geçerli */
    }
    if (!settings.readAloud) window.speechSynthesis?.cancel()
  }, [settings])

  const value: Ctx = {
    settings,
    update: (patch) => setSettings((s) => ({ ...s, ...patch })),
    reset: () => setSettings({ ...DEFAULTS, theme: systemTheme() }),
  }
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>
}

export function useSettings(): Ctx {
  const ctx = useContext(SettingsContext)
  if (!ctx) throw new Error('useSettings, SettingsProvider içinde kullanılmalı')
  return ctx
}

/** Metni Türkçe sesle okur (tarayıcının konuşma sentezi). */
export function speak(text: string) {
  const synth = window.speechSynthesis
  if (!synth) return
  synth.cancel()
  const u = new SpeechSynthesisUtterance(text.replace(/\*\*/g, '').replace(/https?:\/\/\S+/g, 'bağlantı'))
  u.lang = 'tr-TR'
  const voice = synth.getVoices().find((v) => v.lang.toLowerCase().startsWith('tr'))
  if (voice) u.voice = voice
  synth.speak(u)
}

export const canSpeak = typeof window !== 'undefined' && 'speechSynthesis' in window
