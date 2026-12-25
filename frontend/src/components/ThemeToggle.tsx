import { useId, type CSSProperties } from 'react'
import { useSettings } from '../utils/settings'

/**
 * Açık/koyu tema düğmesi. Güneş ışınlarını toplayıp hilale dönüşür.
 * Öğrenci sayfası ve yönetici paneli başlıkları ortak kullanır.
 * className görünürlüğü belirler (ör. "inline-flex" ya da "hidden sm:inline-flex").
 */
export function ThemeToggle({ className = 'inline-flex' }: { className?: string }) {
  const { settings, update } = useSettings()
  const dark = settings.theme === 'dark'
  const maskId = `tema-hilal-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`

  return (
    <button
      type="button"
      role="switch"
      aria-checked={dark}
      aria-label="Koyu tema"
      title={dark ? 'Açık temaya geç' : 'Koyu temaya geç'}
      onClick={() => update({ theme: dark ? 'light' : 'dark' })}
      className={`group/theme ${className} size-9 shrink-0 items-center justify-center rounded-full border transition-colors duration-500 motion-reduce:transition-none ${
        dark
          ? 'border-violet/30 bg-violet/10 text-violet hover:bg-violet/20'
          : 'border-line bg-surface text-body hover:bg-brand-soft hover:text-ink'
      }`}
    >
      <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true" className="overflow-visible">
        <mask id={maskId}>
          <rect x="0" y="0" width="24" height="24" fill="white" />
          <circle
            r="9"
            cx="32"
            cy="-8"
            fill="black"
            className="transition-all duration-500 ease-out motion-reduce:transition-none"
            style={{ cx: dark ? 17 : 32, cy: dark ? 7 : -8 } as CSSProperties}
          />
        </mask>
        <circle
          cx="12"
          cy="12"
          r="5"
          fill="currentColor"
          mask={`url(#${maskId})`}
          className="transition-all duration-500 ease-out motion-reduce:transition-none"
          style={{ r: dark ? 9 : 5 } as CSSProperties}
        />
        <g
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          className={`origin-center transition-all duration-500 ease-out motion-reduce:transition-none ${dark ? 'scale-0 -rotate-90 opacity-0' : 'scale-100 rotate-0 opacity-100 group-hover/theme:rotate-45'}`}
        >
          <line x1="12" y1="1.5" x2="12" y2="3.5" />
          <line x1="12" y1="20.5" x2="12" y2="22.5" />
          <line x1="1.5" y1="12" x2="3.5" y2="12" />
          <line x1="20.5" y1="12" x2="22.5" y2="12" />
          <line x1="4.6" y1="4.6" x2="6" y2="6" />
          <line x1="18" y1="18" x2="19.4" y2="19.4" />
          <line x1="4.6" y1="19.4" x2="6" y2="18" />
          <line x1="18" y1="6" x2="19.4" y2="4.6" />
        </g>
      </svg>
    </button>
  )
}
