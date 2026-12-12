import { ArrowUpRight, CalendarDays, CircleHelp, Landmark, Moon, Sun } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, IME_PAGE_URL } from '../utils/api'
import { useSettings } from '../utils/settings'
import { LogoMark } from './Art'

function useOnline() {
  const [online, setOnline] = useState<boolean | null>(null)
  useEffect(() => {
    let alive = true
    const check = () =>
      api.health().then(
        () => alive && setOnline(true),
        () => alive && setOnline(false),
      )
    check()
    const id = window.setInterval(check, 60_000)
    return () => {
      alive = false
      window.clearInterval(id)
    }
  }, [])
  return online
}

const pill =
  'inline-flex h-11 items-center gap-2 rounded-xl border border-line-strong bg-surface px-3.5 text-[15px] font-medium text-ink hover:border-brand'

export function Header({ onOpenFaq, onOpenCalendar }: { onOpenFaq: () => void; onOpenCalendar: () => void }) {
  const { settings, update } = useSettings()
  const online = useOnline()

  return (
    <header className="shrink-0 border-b border-line bg-surface">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-8 lg:px-12">
        <div className="flex min-w-0 items-center gap-3 text-ink">
          <LogoMark size={48} />
          <span className="flex min-w-0 flex-col">
            <span className="flex flex-wrap items-center gap-2">
              <span className="text-xl font-extrabold tracking-tight">İME Asistanı</span>
              {online !== null && (
                <span className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-0.5 text-xs text-body">
                  <i className={`size-2 rounded-full ${online ? 'bg-green-600' : 'bg-red-500'}`} />
                  {online ? 'Çevrimiçi' : 'Bağlantı yok'}
                </span>
              )}
            </span>
            <span className="hidden text-sm text-muted sm:block">Bilgisayar Mühendisliği · İşletmede Mesleki Eğitim</span>
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button type="button" onClick={onOpenFaq} className={`${pill} xl:hidden`}>
            <CircleHelp size={20} className="text-brand" aria-hidden="true" />
            SSS
          </button>
          <button type="button" onClick={onOpenCalendar} className={`${pill} xl:hidden`}>
            <CalendarDays size={20} className="text-brand" aria-hidden="true" />
            <span className="hidden sm:inline">Takvim</span>
            <span className="sr-only sm:hidden">Takvim</span>
          </button>
          <div role="group" aria-label="Tema" className="flex gap-0.5 rounded-xl bg-brand-soft/70 p-1 dark:bg-white/5">
            {(
              [
                { value: 'light', label: 'Açık tema', Icon: Sun },
                { value: 'dark', label: 'Koyu tema', Icon: Moon },
              ] as const
            ).map(({ value, label, Icon }) => (
              <button
                key={value}
                type="button"
                aria-label={label}
                aria-pressed={settings.theme === value}
                onClick={() => update({ theme: value })}
                className={`inline-flex size-9 items-center justify-center rounded-lg transition ${
                  settings.theme === value ? 'bg-surface text-ink shadow-sm' : 'text-muted hover:text-ink'
                }`}
              >
                <Icon size={18} aria-hidden="true" />
              </button>
            ))}
          </div>
          <a
            href={IME_PAGE_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="group inline-flex h-11 items-center gap-2.5 rounded-xl border border-brand-line bg-brand-soft p-1.5 text-[15px] font-semibold text-brand no-underline transition hover:border-brand sm:pr-3.5"
          >
            <span className="inline-flex size-8 items-center justify-center rounded-lg bg-brand text-brand-ink" aria-hidden="true">
              <Landmark size={17} />
            </span>
            <span className="hidden sm:inline">İME sayfası</span>
            <span className="sr-only sm:hidden">İME sayfası</span>
            <ArrowUpRight size={16} className="hidden transition group-hover:translate-x-0.5 group-hover:-translate-y-0.5 sm:block" aria-hidden="true" />
            <span className="sr-only"> (yeni sekmede açılır)</span>
          </a>
        </div>
      </div>
    </header>
  )
}
