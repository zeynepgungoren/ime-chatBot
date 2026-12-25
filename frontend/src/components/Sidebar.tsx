import { CalendarDays, Check, ChevronDown, CircleHelp, ClipboardCheck, FileText, LayoutGrid, Pin, Presentation, Search, X, type LucideIcon } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type FaqItem } from '../utils/api'
import { RichText } from '../utils/richText'
import { normalize } from '../utils/text'

const card = 'rounded-[20px] border border-line bg-surface p-5 shadow-[0_8px_30px_rgba(15,27,61,0.05)] sm:px-6'
const ALL = 'Tümü'
const OTHER = 'Diğer'
// Sunucudaki faq_service.CATEGORIES ile aynı sıra
const CATEGORIES = ['Takvim ve Tarihler', 'Başvuru ve Kontenjan', 'Rapor, Sunum ve Değerlendirme', 'Belgeler ve Formlar', OTHER]
// Düğmelerde kısa ad ve simge; tam ad ekran okuyucuda ve fareyle üzerine gelince görünür
const CATEGORY_STYLE: Record<string, { short: string; Icon: LucideIcon }> = {
  [ALL]: { short: 'Tümü', Icon: LayoutGrid },
  'Takvim ve Tarihler': { short: 'Takvim', Icon: CalendarDays },
  'Başvuru ve Kontenjan': { short: 'Başvuru', Icon: ClipboardCheck },
  'Rapor, Sunum ve Değerlendirme': { short: 'Rapor', Icon: Presentation },
  'Belgeler ve Formlar': { short: 'Belgeler', Icon: FileText },
  [OTHER]: { short: 'Diğer', Icon: CircleHelp },
}

export function FaqCard() {
  const [items, setItems] = useState<FaqItem[] | null>(null)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState(ALL)

  useEffect(() => {
    api.faq().then(setItems, (e) => setError(e instanceof ApiError ? e.message : 'Sorular yüklenemedi.'))
  }, [])

  const categories = useMemo(() => {
    const present = new Set((items ?? []).map((f) => f.category))
    const extra = [...present].filter((c) => !CATEGORIES.includes(c))
    return [ALL, ...[...CATEGORIES.filter((c) => c !== OTHER), ...extra, OTHER].filter((c) => present.has(c))]
  }, [items])

  // Aramayla eşleşenler; kategori sayıları da bunlardan hesaplanır
  const matching = useMemo(() => {
    const q = normalize(query.trim())
    return (items ?? []).filter((f) => !q || normalize(`${f.question} ${f.answer}`).includes(q))
  }, [items, query])

  const counts = useMemo(() => {
    const n: Record<string, number> = { [ALL]: matching.length }
    for (const f of matching) n[f.category] = (n[f.category] ?? 0) + 1
    return n
  }, [matching])

  const visible = useMemo(
    () => matching.filter((f) => category === ALL || f.category === category),
    [matching, category],
  )


  return (
    <section id="sss" aria-labelledby="sss-title" className={`${card} flex h-full min-h-0 flex-col gap-3`}>
      <h2 id="sss-title" className="m-0 text-[19px] font-bold text-ink">
        Sıkça sorulan sorular
      </h2>
      <label className="flex h-12 items-center gap-2.5 rounded-xl border border-line-strong px-3.5 text-muted focus-within:border-brand focus-within:ring-3 focus-within:ring-brand/25">
        <Search size={18} aria-hidden="true" />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Sorularda ara…"
          aria-label="Sıkça sorulan sorularda ara"
          className="min-w-0 flex-1 border-0 bg-transparent text-base text-ink outline-none focus-in-parent"
        />
      </label>
      {categories.length > 2 && (
        <div role="group" aria-label="Konuya göre süz" className="grid grid-cols-3 gap-1 rounded-2xl bg-brand-soft/50 p-1.5 dark:bg-white/5">
          {categories.map((c) => {
            const { short, Icon } = CATEGORY_STYLE[c] ?? { short: c, Icon: CircleHelp }
            const n = counts[c] ?? 0
            return (
              <button
                key={c}
                type="button"
                aria-pressed={category === c}
                aria-label={`${c}, ${n} soru`}
                title={c}
                onClick={() => setCategory(c)}
                className="group/cat relative flex min-h-14 min-w-0 flex-col items-center justify-center gap-1 rounded-xl px-1 py-2 text-[12.5px] leading-tight font-medium text-body transition-colors hover:bg-surface hover:text-ink aria-pressed:bg-brand aria-pressed:text-brand-ink aria-pressed:shadow-sm"
              >
                <Icon size={18} aria-hidden="true" className="shrink-0 text-brand group-aria-pressed/cat:text-brand-ink" />
                <span className="max-w-full truncate">{short}</span>
                <span aria-hidden="true" className="absolute top-1 right-1.5 text-[10px] leading-none font-semibold text-muted tabular-nums group-aria-pressed/cat:text-brand-ink/80">
                  {n}
                </span>
              </button>
            )
          })}
        </div>
      )}

      <div aria-live="polite">
        {error && <p className="m-0 text-sm text-danger">{error}</p>}
        {!error && items === null && <p className="m-0 text-sm text-muted">Yükleniyor…</p>}
        {items && !items.length && (
          <p className="m-0 text-sm text-muted">Henüz sıkça sorulan soru yok. Liste, sorulan sorulardan her gece güncellenir.</p>
        )}
        {items && items.length > 0 && !visible.length && (
          <p className="m-0 text-sm text-muted">Aramanla eşleşen soru yok. Sorunu asistana sorabilirsin.</p>
        )}
      </div>

      <div className="-mx-2 min-h-0 flex-1 overflow-y-auto px-2">
        {visible.map((f) => (
          <details key={f.id} className="group border-b border-line last:border-b-0">
            <summary className="flex min-h-13 cursor-pointer list-none items-center gap-3 py-2.5 text-[15px] text-ink [&::-webkit-details-marker]:hidden">
              <Pin size={18} className="shrink-0 text-brand" aria-hidden="true" />
              <span className="min-w-0 flex-1 group-open:font-semibold">{f.question}</span>
              <ChevronDown size={16} className="shrink-0 text-muted transition group-open:rotate-180" aria-hidden="true" />
            </summary>
            <div className="flex flex-col gap-2 pb-3.5 pl-[30px] text-sm leading-relaxed text-body">
              {f.is_manual && (
                <span className="w-fit rounded-lg bg-warn-bg px-2.5 py-0.5 text-[13px] font-semibold text-warn-ink">Danışman cevabı</span>
              )}
              <RichText text={f.answer} />
            </div>
          </details>
        ))}
      </div>
    </section>
  )
}

export function GeneralFeedbackDialog({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState('')
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent'>('idle')
  const [error, setError] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    ref.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      previous?.focus()
    }
  }, [onClose])

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!text.trim()) {
      setError('Lütfen birkaç kelime yaz.')
      return
    }
    setStatus('sending')
    setError('')
    try {
      await api.feedback({ rating: 'genel', comment: text.trim() })
      setStatus('sent')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Gönderilemedi.')
      setStatus('idle')
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/30 p-4 sm:items-center" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-labelledby="gb-title" className="w-full max-w-md rounded-[20px] bg-surface p-6 shadow-2xl">
        <div className="mb-3 flex items-center justify-between">
          <h2 id="gb-title" className="m-0 text-lg font-bold text-ink">
            Asistan hakkında geri bildirim
          </h2>
          <button type="button" onClick={onClose} aria-label="Kapat" className="inline-flex size-11 items-center justify-center rounded-xl border border-line-strong text-body">
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        {status === 'sent' ? (
          <div className="flex flex-col gap-4">
            <p role="status" className="m-0 flex items-center gap-2 font-medium text-ok">
              <Check size={18} aria-hidden="true" /> Teşekkürler, geri bildirimin bize ulaştı.
            </p>
            <button type="button" onClick={onClose} className="h-11 rounded-xl bg-brand font-semibold text-brand-ink">
              Kapat
            </button>
          </div>
        ) : (
          <form onSubmit={submit} className="flex flex-col gap-3">
            <label htmlFor="gb-text" className="text-sm text-body">
              Neyi beğendin, neyi geliştirelim? Kişisel bilgi yazmamanı rica ederiz.
            </label>
            <textarea
              id="gb-text"
              ref={ref}
              rows={4}
              maxLength={1000}
              value={text}
              onChange={(e) => setText(e.target.value)}
              className="resize-none rounded-xl border border-line-strong bg-surface px-3 py-2.5 text-base text-ink"
            />
            {error && (
              <p role="alert" className="m-0 text-sm text-danger">
                {error}
              </p>
            )}
            <button type="submit" disabled={status === 'sending'} className="h-11 rounded-xl bg-brand font-semibold text-brand-ink disabled:opacity-60">
              {status === 'sending' ? 'Gönderiliyor…' : 'Gönder'}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
