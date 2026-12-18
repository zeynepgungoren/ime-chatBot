import { Check, Copy, Flag, Volume2 } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import { api, ApiError } from '../utils/api'
import { speak, useSettings } from '../utils/settings'

const REASONS = [
  { value: 'yanlis', label: 'Bilgi yanlış' },
  { value: 'eksik', label: 'Eksik' },
  { value: 'guncel_degil', label: 'Güncel değil' },
  { value: 'anlasilmadi', label: 'Anlaşılmadı' },
] as const

const iconBtn =
  'inline-flex size-10 items-center justify-center rounded-xl border border-line-strong bg-surface text-body hover:border-brand hover:text-brand'
const textBtn =
  'inline-flex h-10 items-center gap-1.5 rounded-xl border border-line-strong bg-surface px-3 text-sm font-medium text-body hover:border-brand hover:text-brand aria-expanded:border-brand aria-expanded:text-brand'

/** Cevabın altındaki satır: kopyala, hata bildir, sesli dinle.
 *  "Hata bildir" seçilince neden ve isteğe bağlı açıklama sorulur; bildirim soru ve
 *  cevapla birlikte yöneticiye (panel ve e-posta) iletilir. */
export function AnswerActions({ question, answer }: { question: string; answer: string }) {
  const { settings } = useSettings()
  const [reportOpen, setReportOpen] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const [comment, setComment] = useState('')
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent'>('idle')
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)
  const formRef = useRef<HTMLDivElement>(null)
  const id = useId()

  useEffect(() => {
    if (reportOpen) formRef.current?.querySelector('button')?.focus()
  }, [reportOpen])

  async function submit() {
    if (!reason && !comment.trim()) {
      setError('Lütfen bir neden seç ya da kısaca açıkla.')
      return
    }
    setStatus('sending')
    setError('')
    try {
      await api.feedback({ rating: 'hata', reason, comment: comment.trim() || null, question, answer })
      setStatus('sent')
      setReportOpen(false)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Gönderilemedi.')
      setStatus('idle')
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(answer.replace(/\*\*/g, ''))
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      /* pano izni yok */
    }
  }

  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center gap-1.5 text-sm text-muted">
        <button type="button" className={iconBtn} aria-label={copied ? 'Kopyalandı' : 'Cevabı kopyala'} title="Kopyala" onClick={copy}>
          {copied ? <Check size={18} aria-hidden="true" /> : <Copy size={18} aria-hidden="true" />}
        </button>
        {status === 'sent' ? (
          <span role="status" className="ml-1 inline-flex items-center gap-1.5 font-medium text-ok">
            <Check size={16} aria-hidden="true" /> Teşekkürler, hata bildirimin iletildi.
          </span>
        ) : (
          <button
            type="button"
            className={textBtn}
            aria-expanded={reportOpen}
            onClick={() => {
              setReportOpen(!reportOpen)
              setError('')
            }}
          >
            <Flag size={16} aria-hidden="true" />
            Hata bildir
          </button>
        )}
        {settings.readAloud && (
          <button type="button" className={iconBtn} aria-label="Cevabı sesli dinle" onClick={() => speak(answer)}>
            <Volume2 size={18} aria-hidden="true" />
          </button>
        )}
      </div>

      {reportOpen && status !== 'sent' && (
        <div ref={formRef} className="flex max-w-xl flex-col gap-3 rounded-2xl border border-brand-line bg-surface p-4 shadow-sm">
          <span id={`${id}-t`} className="text-[15px] font-bold text-ink">
            Bu cevapta ne hatalı?
          </span>
          <div role="group" aria-labelledby={`${id}-t`} className="flex flex-wrap gap-2">
            {REASONS.map((r) => (
              <button
                key={r.value}
                type="button"
                aria-pressed={reason === r.value}
                onClick={() => setReason(reason === r.value ? null : r.value)}
                className="min-h-10 rounded-full border border-line-strong px-3.5 text-sm text-ink aria-pressed:border-brand aria-pressed:bg-brand-soft aria-pressed:font-semibold aria-pressed:text-brand"
              >
                {r.label}
              </button>
            ))}
          </div>
          <label htmlFor={`${id}-c`} className="sr-only">
            Açıklama
          </label>
          <textarea
            id={`${id}-c`}
            rows={2}
            maxLength={1000}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Doğrusu ne olmalı? Kısaca açıkla (isteğe bağlı)"
            className="resize-none rounded-xl border border-line-strong bg-surface px-3 py-2.5 text-base text-ink"
          />
          <p className="m-0 text-[13px] text-muted">Bildirimin soru ve cevapla birlikte İME Komisyonu'na iletilir. Kişisel bilgi yazma.</p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={status === 'sending'}
              onClick={submit}
              className="h-11 rounded-xl bg-brand px-5 text-sm font-semibold text-brand-ink disabled:opacity-60"
            >
              {status === 'sending' ? 'Gönderiliyor…' : 'Gönder'}
            </button>
            <button type="button" onClick={() => setReportOpen(false)} className="h-11 rounded-xl border border-line-strong px-4 text-sm font-medium text-ink">
              Vazgeç
            </button>
          </div>
          {error && (
            <p role="alert" className="m-0 text-sm text-danger">
              {error}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
