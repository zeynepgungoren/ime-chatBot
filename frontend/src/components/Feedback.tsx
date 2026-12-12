import { Check, Copy, ThumbsDown, ThumbsUp, Volume2 } from 'lucide-react'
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
  'inline-flex size-10 items-center justify-center rounded-xl border border-line-strong bg-surface text-body hover:border-brand hover:text-brand aria-pressed:border-brand aria-pressed:bg-brand aria-pressed:text-brand-ink'

/** Cevabın altındaki satır: işe yaradı mı (👍/👎), kopyala, sesli dinle.
 *  👎 seçilince neden ve isteğe bağlı açıklama sorulur. */
export function AnswerActions({ question, answer }: { question: string; answer: string }) {
  const { settings } = useSettings()
  const [rating, setRating] = useState<'iyi' | 'kotu' | null>(null)
  const [reason, setReason] = useState<string | null>(null)
  const [comment, setComment] = useState('')
  const [status, setStatus] = useState<'idle' | 'sending' | 'sent'>('idle')
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)
  const formRef = useRef<HTMLDivElement>(null)
  const id = useId()

  useEffect(() => {
    if (rating === 'kotu') formRef.current?.querySelector('button')?.focus()
  }, [rating])

  async function submit(r: 'iyi' | 'kotu') {
    setStatus('sending')
    setError('')
    try {
      await api.feedback({ rating: r, reason: r === 'kotu' ? reason : null, comment: comment.trim() || null, question, answer })
      setStatus('sent')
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
        {status === 'sent' ? (
          <span role="status" className="mr-1 inline-flex items-center gap-1.5 font-medium text-ok">
            <Check size={16} aria-hidden="true" /> Geri bildirimin için teşekkürler.
          </span>
        ) : (
          <>
            <span className="mr-1">Bu cevap işine yaradı mı?</span>
            <button
              type="button"
              className={iconBtn}
              aria-label="Evet, işime yaradı"
              aria-pressed={rating === 'iyi'}
              disabled={status === 'sending'}
              onClick={() => {
                setRating('iyi')
                submit('iyi')
              }}
            >
              <ThumbsUp size={18} aria-hidden="true" />
            </button>
            <button
              type="button"
              className={iconBtn}
              aria-label="Hayır, işime yaramadı"
              aria-pressed={rating === 'kotu'}
              aria-expanded={rating === 'kotu'}
              disabled={status === 'sending'}
              onClick={() => setRating(rating === 'kotu' ? null : 'kotu')}
            >
              <ThumbsDown size={18} aria-hidden="true" />
            </button>
          </>
        )}
        <button type="button" className={iconBtn} aria-label={copied ? 'Kopyalandı' : 'Cevabı kopyala'} onClick={copy}>
          {copied ? <Check size={18} aria-hidden="true" /> : <Copy size={18} aria-hidden="true" />}
        </button>
        {settings.readAloud && (
          <button type="button" className={iconBtn} aria-label="Cevabı sesli dinle" onClick={() => speak(answer)}>
            <Volume2 size={18} aria-hidden="true" />
          </button>
        )}
      </div>

      {rating === 'kotu' && status !== 'sent' && (
        <div ref={formRef} className="flex max-w-xl flex-col gap-3 rounded-2xl border border-brand-line bg-surface p-4 shadow-sm">
          <span id={`${id}-t`} className="text-[15px] font-bold text-ink">
            Neyi düzeltelim?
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
            placeholder="İstersen kısaca açıkla (isteğe bağlı)"
            className="resize-none rounded-xl border border-line-strong bg-surface px-3 py-2.5 text-base text-ink"
          />
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={status === 'sending'}
              onClick={() => submit('kotu')}
              className="h-11 rounded-xl bg-brand px-5 text-sm font-semibold text-brand-ink disabled:opacity-60"
            >
              {status === 'sending' ? 'Gönderiliyor…' : 'Gönder'}
            </button>
            <button type="button" onClick={() => setRating(null)} className="h-11 rounded-xl border border-line-strong px-4 text-sm font-medium text-ink">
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
      {error && rating !== 'kotu' && (
        <p role="alert" className="m-0 text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
