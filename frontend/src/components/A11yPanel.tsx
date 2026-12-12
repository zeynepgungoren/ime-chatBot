import {
  Accessibility,
  CaseSensitive,
  Contrast,
  Keyboard,
  Link2,
  ListCollapse,
  Moon,
  Pause,
  Type,
  Volume2,
  X,
  type LucideIcon,
} from 'lucide-react'
import { useEffect, useRef, type ReactNode } from 'react'
import { canSpeak, useSettings, type Settings } from '../utils/settings'

function Row({ Icon, title, hint, children }: { Icon: LucideIcon; title: string; hint: string; children?: ReactNode }) {
  return (
    <div className="flex min-h-16 items-center gap-3.5 border-b border-line py-2.5 last:border-b-0">
      <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand" aria-hidden="true">
        <Icon size={20} />
      </span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="text-[15px] font-semibold text-ink">{title}</span>
        <span className="text-[13px] text-muted">{hint}</span>
      </span>
      {children}
    </div>
  )
}

function Switch({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-[30px] w-[50px] shrink-0 rounded-full transition ${checked ? 'bg-brand' : 'bg-line-strong'}`}
    >
      <i className={`absolute top-[3px] size-6 rounded-full bg-white shadow transition-all ${checked ? 'left-[23px]' : 'left-[3px]'}`} />
    </button>
  )
}

function Segment<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { value: T; label: ReactNode; aria: string }[]
  onChange: (v: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="flex shrink-0 gap-0.5 rounded-xl bg-brand-soft/70 p-[3px] dark:bg-white/5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          aria-label={o.aria}
          onClick={() => onChange(o.value)}
          className={`h-[38px] min-w-11 rounded-[9px] px-2.5 font-semibold ${
            value === o.value ? 'bg-surface text-brand shadow-sm' : 'text-body'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function A11yPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { settings, update, reset } = useSettings()
  const panelRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const set = <K extends keyof Settings>(k: K) => (v: Settings[K]) => update({ [k]: v } as Partial<Settings>)

  useEffect(() => {
    if (!open) return
    const previous = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      // Odak panelin içinde kalsın
      if (e.key === 'Tab' && panelRef.current) {
        const items = panelRef.current.querySelectorAll<HTMLElement>('button, [href], input')
        const first = items[0]
        const last = items[items.length - 1]
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      previous?.focus()
    }
  }, [open, onClose])

  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/30" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="a11y-title"
        className="flex h-full w-full max-w-[420px] flex-col bg-surface shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-line px-6 pt-5 pb-4">
          <div className="flex items-center gap-3">
            <span className="inline-flex size-10 items-center justify-center rounded-xl bg-brand text-brand-ink" aria-hidden="true">
              <Accessibility size={22} />
            </span>
            <div className="flex flex-col">
              <h2 id="a11y-title" className="m-0 text-xl font-bold text-ink">Erişilebilirlik</h2>
              <span className="text-[13px] text-muted">Ayarlar bu tarayıcıda hatırlanır</span>
            </div>
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Paneli kapat"
            className="inline-flex size-11 items-center justify-center rounded-xl border border-line-strong text-body"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-6 py-1.5">
          <Row Icon={Type} title="Yazı boyutu" hint="Tüm metinleri büyütür">
            <Segment
              label="Yazı boyutu"
              value={settings.fontSize}
              onChange={set('fontSize')}
              options={[
                { value: 'normal', label: <span className="text-[13px]">A</span>, aria: 'Normal' },
                { value: 'large', label: <span className="text-base">A</span>, aria: 'Büyük' },
                { value: 'xlarge', label: <span className="text-[19px]">A</span>, aria: 'Çok büyük' },
              ]}
            />
          </Row>
          <Row Icon={Contrast} title="Yüksek kontrast" hint="Renkleri belirginleştirir">
            <Switch label="Yüksek kontrast" checked={settings.highContrast} onChange={set('highContrast')} />
          </Row>
          <Row Icon={Moon} title="Koyu tema" hint="Göz yorgunluğunu azaltır">
            <Switch label="Koyu tema" checked={settings.theme === 'dark'} onChange={(v) => update({ theme: v ? 'dark' : 'light' })} />
          </Row>
          <Row Icon={CaseSensitive} title="Kolay okunur yazı tipi" hint="Ayırt etmesi kolay harfler">
            <Switch label="Kolay okunur yazı tipi" checked={settings.easyFont} onChange={set('easyFont')} />
          </Row>
          <Row Icon={ListCollapse} title="Satır aralığı" hint="Satırlar arasını açar">
            <Segment
              label="Satır aralığı"
              value={settings.wideLines ? 'wide' : 'normal'}
              onChange={(v) => update({ wideLines: v === 'wide' })}
              options={[
                { value: 'normal', label: 'Normal', aria: 'Normal satır aralığı' },
                { value: 'wide', label: 'Geniş', aria: 'Geniş satır aralığı' },
              ]}
            />
          </Row>
          <Row Icon={Link2} title="Bağlantıları vurgula" hint="Bağlantıların altını çizer">
            <Switch label="Bağlantıları vurgula" checked={settings.highlightLinks} onChange={set('highlightLinks')} />
          </Row>
          <Row Icon={Pause} title="Animasyonları durdur" hint="Hareketli öğeleri kapatır">
            <Switch label="Animasyonları durdur" checked={settings.reduceMotion} onChange={set('reduceMotion')} />
          </Row>
          {canSpeak && (
            <Row Icon={Volume2} title="Cevapları sesli oku" hint="Her cevabın yanında dinle düğmesi">
              <Switch label="Cevapları sesli oku" checked={settings.readAloud} onChange={set('readAloud')} />
            </Row>
          )}
          <Row Icon={Keyboard} title="Klavye kısayolları" hint="/ soru kutusuna gider · Esc paneli kapatır · Tab ile gezinin" />
        </div>

        <div className="flex gap-2.5 border-t border-line px-6 pt-4 pb-5">
          <button type="button" onClick={reset} className="h-12 flex-1 rounded-xl border border-line-strong bg-surface font-semibold text-ink">
            Tümünü sıfırla
          </button>
          <button type="button" onClick={onClose} className="h-12 flex-1 rounded-xl bg-brand font-semibold text-brand-ink">
            Tamam
          </button>
        </div>
      </div>
    </div>
  )
}
