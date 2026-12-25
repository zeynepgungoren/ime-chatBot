import { ArrowUpRight, CalendarDays, CircleHelp, Landmark } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, IME_PAGE_URL } from '../utils/api'
import { LogoMark } from './Art'
import { ThemeToggle } from './ThemeToggle'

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

const iconBtn =
  'inline-flex h-10 min-w-9 items-center justify-center gap-2 rounded-xl px-1.5 text-[15px] sm:px-2.5 font-medium text-body transition-colors hover:bg-brand-soft hover:text-ink dark:hover:bg-white/5'

export function Header({ onOpenFaq, onOpenCalendar }: { onOpenFaq: () => void; onOpenCalendar: () => void }) {
  const online = useOnline()

  return (
    <header className="mx-auto w-full max-w-[1600px] shrink-0 px-3 pt-3 sm:px-6 sm:pt-4">
      <div className="flex items-center justify-between gap-3 rounded-2xl border border-line bg-surface/75 py-2 pr-2 pl-2.5 shadow-[0_4px_24px_rgba(15,27,61,0.06)] backdrop-blur-xl sm:pr-2.5 sm:pl-3">
        <div className="flex min-w-0 items-center gap-3 text-ink">
          <span className="relative shrink-0">
            <LogoMark size={40} />
            {online !== null && (
              <span
                className={`absolute -right-0.5 -bottom-0.5 size-3.5 rounded-full border-[2.5px] border-surface ${online ? 'bg-green-500' : 'bg-red-500'}`}
                title={online ? 'Çevrimiçi' : 'Bağlantı yok'}
              >
                <span className="sr-only">{online ? 'Çevrimiçi' : 'Bağlantı yok'}</span>
              </span>
            )}
          </span>
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="truncate text-[10px] font-semibold uppercase leading-none tracking-wide text-brand sm:text-[11px] sm:tracking-wider">Balıkesir Üniversitesi</span>
            <span className="truncate text-lg leading-tight font-extrabold tracking-tight">İME Asistanı</span>
          </span>
          <span className="hidden h-8 w-px shrink-0 bg-line lg:block" aria-hidden="true" />
          <span className="hidden min-w-0 flex-col text-[13px] leading-snug text-muted lg:flex">
            <span>Bilgisayar Mühendisliği</span>
            <span>İşletmede Mesleki Eğitim (İME)</span>
          </span>
        </div>

        <nav aria-label="Üst menü" className="flex shrink-0 items-center gap-0.5 sm:gap-1">
          <button type="button" onClick={onOpenFaq} className={`${iconBtn} lg:hidden`}>
            <CircleHelp size={20} className="text-brand" aria-hidden="true" />
            <span className="hidden sm:inline">SSS</span>
            <span className="sr-only sm:hidden">Sıkça sorulan sorular</span>
          </button>
          <button type="button" onClick={onOpenCalendar} className={`${iconBtn} xl:hidden`}>
            <CalendarDays size={20} className="text-brand" aria-hidden="true" />
            <span className="hidden sm:inline">Takvim</span>
            <span className="sr-only sm:hidden">Takvim</span>
          </button>
          <ThemeToggle className="hidden sm:inline-flex" />
          <span className="mx-1 hidden h-6 w-px bg-line sm:block" aria-hidden="true" />
          <a
            href={IME_PAGE_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="group inline-flex h-10 items-center gap-2 rounded-xl bg-brand px-2.5 text-[15px] font-semibold text-brand-ink no-underline shadow-[0_4px_14px_rgba(47,91,234,0.28)] transition hover:brightness-110 sm:px-4"
          >
            <Landmark size={18} aria-hidden="true" />
            <span className="hidden sm:inline">İME sayfası</span>
            <span className="sr-only sm:hidden">İME sayfası</span>
            <ArrowUpRight size={16} className="hidden transition group-hover:translate-x-0.5 group-hover:-translate-y-0.5 sm:block" aria-hidden="true" />
            <span className="sr-only"> (yeni sekmede açılır)</span>
          </a>
        </nav>
      </div>
    </header>
  )
}
