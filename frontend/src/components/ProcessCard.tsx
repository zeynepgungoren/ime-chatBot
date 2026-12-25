import { Check, CalendarDays } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, ApiError, type Calendar } from '../utils/api'

/** "YYYY-MM-DD" yerel tarih olarak (UTC'ye kaymasın) */
function parseDay(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}

function todayIso(): string {
  const t = new Date()
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`
}

const DAY = 86_400_000
const daysBetween = (a: string, b: string) => Math.round((parseDay(b).getTime() - parseDay(a).getTime()) / DAY)

const shortDate = (iso: string) => parseDay(iso).toLocaleDateString('tr-TR', { day: 'numeric', month: 'short' })
const longDate = (iso: string) => parseDay(iso).toLocaleDateString('tr-TR', { day: 'numeric', month: 'long', year: 'numeric', weekday: 'long' })

/** "20–25 Oca", "8 Şub – 9 Haz", "15 Oca" */
function dateRange(start: string, end: string): string {
  if (start === end) return shortDate(end)
  const a = parseDay(start)
  const b = parseDay(end)
  if (a.getMonth() === b.getMonth() && a.getFullYear() === b.getFullYear()) return `${a.getDate()}–${shortDate(end)}`
  return `${shortDate(start)} – ${shortDate(end)}`
}

type Row = { date: string; title: string }

/** Aktif İME takviminden süreç adımları, sıradaki son tarihe kalan gün ve tarih listesi. */
export function ProcessCard() {
  const [cal, setCal] = useState<Calendar | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.calendar().then(setCal, (e) => setError(e instanceof ApiError && e.status === 404 ? 'Şu anda yayımlanmış bir İME takvimi yok.' : 'Takvim yüklenemedi.'))
  }, [])

  const card = 'flex min-h-0 flex-col gap-4 overflow-y-auto rounded-[20px] border border-line bg-surface p-5 shadow-[0_8px_30px_rgba(15,27,61,0.05)] sm:px-6'

  if (!cal)
    return (
      <section aria-labelledby="surec-title" className={card}>
        <h2 id="surec-title" className="m-0 text-[19px] font-bold text-ink">
          İME süreci
        </h2>
        <p className="m-0 text-sm text-muted" aria-live="polite">
          {error || 'Yükleniyor…'}
        </p>
      </section>
    )

  const today = todayIso()
  const rows: Row[] = [...cal.events]
  if (cal.ime_start) rows.push({ date: cal.ime_start, title: 'İME dönemi başlıyor' })
  if (cal.ime_end) rows.push({ date: cal.ime_end, title: 'İME dönemi sona eriyor' })
  rows.sort((a, b) => a.date.localeCompare(b.date))

  const next = rows.find((r) => r.date >= today)
  const prev = [...rows].reverse().find((r) => r.date < today)
  const activeIndex = cal.phases.findIndex((p) => p.end >= today)

  let progress = 100
  let left: number | null = null
  if (next) {
    left = daysBetween(today, next.date)
    const from = prev?.date ?? cal.updated ?? today
    const span = Math.max(1, daysBetween(from, next.date))
    progress = Math.min(100, Math.max(4, ((span - left) / span) * 100))
  }

  return (
    <section aria-labelledby="surec-title" className={card}>
      <div className="flex flex-col gap-0.5">
        <h2 id="surec-title" className="m-0 text-[19px] font-bold text-ink">
          İME süreci
        </h2>
        <span className="text-sm text-muted">
          {[cal.academic_year, cal.term && `${cal.term} yarıyılı`].filter(Boolean).join(' ')} takvimine göre
        </span>
      </div>

      {cal.phases.length > 0 && (
        <ol className="m-0 flex list-none p-0" aria-label="Süreç adımları">
          {cal.phases.map((p, i) => {
            const done = activeIndex === -1 || i < activeIndex
            const active = i === activeIndex
            const last = i === cal.phases.length - 1
            const range = dateRange(p.start, p.end)
            return (
              <li key={p.key} className="relative flex flex-1 flex-col items-center gap-2 text-center" aria-current={active ? 'step' : undefined}>
                {!last && (
                  <span aria-hidden="true" className={`absolute top-[17px] left-1/2 h-[3px] w-full ${done ? 'bg-brand' : 'bg-line'}`} />
                )}
                <span
                  className={`relative inline-flex size-9 items-center justify-center rounded-full text-sm font-bold ${
                    done
                      ? 'bg-brand text-brand-ink'
                      : active
                        ? 'bg-brand text-brand-ink ring-[5px] ring-brand-soft'
                        : 'border-2 border-line-strong bg-surface text-body'
                  }`}
                >
                  {done ? <Check size={18} aria-hidden="true" /> : i + 1}
                  <span className="sr-only">{done ? ' (tamamlandı)' : active ? ' (şu anki adım)' : ''}</span>
                </span>
                <span className={`px-0.5 text-[13px] leading-tight ${active ? 'font-semibold text-ink' : 'text-body'}`}>
                  {p.label}
                  <span className="mt-0.5 block text-[11px] font-normal text-muted">{active ? 'şu an' : range}</span>
                </span>
              </li>
            )
          })}
        </ol>
      )}

      {next && left !== null ? (
        <div className="flex flex-col gap-2 rounded-2xl bg-brand-soft/60 p-3.5 dark:bg-white/5">
          <div className="flex items-start justify-between gap-3 text-sm">
            <span className="text-body">
              <span className="block font-semibold text-ink">Sıradaki son tarih</span>
              {next.title}
            </span>
            <strong className="shrink-0 text-lg leading-none text-ok">{left === 0 ? 'Bugün' : `${left} gün`}</strong>
          </div>
          <div
            role="progressbar"
            aria-label="Sıradaki son tarihe kalan süre"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(progress)}
            className="h-2 overflow-hidden rounded-full bg-line"
          >
            <div className="h-full rounded-full bg-gradient-to-r from-brand to-orange-400" style={{ width: `${progress}%` }} />
          </div>
          <span className="text-xs text-muted">{longDate(next.date)}</span>
        </div>
      ) : (
        <p className="m-0 text-sm text-muted">Bu takvimdeki bütün tarihler geçti.</p>
      )}

      <div className="flex min-h-40 flex-1 flex-col gap-2">
        <h3 className="m-0 flex items-center gap-2 text-sm font-semibold text-ink">
          <CalendarDays size={16} className="text-brand" aria-hidden="true" />
          Önemli tarihler
        </h3>
        <ul className="-mx-1 m-0 min-h-0 list-none overflow-y-auto p-0 px-1">
          {rows.map((r) => {
            const past = r.date < today
            const isNext = r === next
            return (
              <li key={`${r.date}-${r.title}`} className={`flex gap-3 border-b border-line py-2.5 last:border-b-0 ${past ? 'opacity-60' : ''}`}>
                <span
                  className={`flex w-14 shrink-0 flex-col items-center justify-center rounded-xl py-1 text-center leading-tight ${
                    isNext ? 'bg-brand text-brand-ink' : 'bg-brand-soft text-brand dark:bg-white/5'
                  }`}
                >
                  <span className="text-base font-bold">{parseDay(r.date).getDate()}</span>
                  <span className="text-[11px] font-medium">{parseDay(r.date).toLocaleDateString('tr-TR', { month: 'short' })}</span>
                </span>
                <span className="flex min-w-0 flex-1 items-center gap-2 text-[13px] leading-snug text-body">
                  {past && <Check size={15} className="shrink-0 text-ok" aria-label="Geçti" />}
                  <span className={isNext ? 'font-semibold text-ink' : ''}>{r.title}</span>
                </span>
              </li>
            )
          })}
        </ul>
      </div>
      {cal.updated && <span className="mt-auto text-xs text-muted">Takvim güncellemesi: {parseDay(cal.updated).toLocaleDateString('tr-TR')}</span>}
    </section>
  )
}
