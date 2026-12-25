import { AlertTriangle, ArrowRight, Building2, CalendarDays, Clock, Download, ExternalLink, Eye, FileText, PenLine } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api, ApiError, isShownTemplate, type ChatResponse, type FaqItem, type HistoryTurn, type Template } from '../utils/api'
import { previewUrl } from '../utils/preview'
import { RichText } from '../utils/richText'
import { BotAvatar, HeroArt } from './Art'
import { AnswerActions } from './Feedback'
import { ForwardBox } from './ForwardBox'
import { PreviewDialog } from './PreviewDialog'
import { GeneralFeedbackDialog } from './Sidebar'

const MAX_CHARS = 500
const MAX_HISTORY_TURNS = 3 // Takip soruları için sunucuya gönderilen son soru-cevap sayısı

const TOPICS = [
  { label: 'Başvuru ve AGNO', question: 'İME başvurusu için AGNO şartı nedir?', Icon: PenLine },
  { label: 'Önemli tarihler', question: 'İME takvimindeki önemli tarihler neler?', Icon: CalendarDays },
  { label: 'Devamsızlık sınırı', question: 'İME süresince devamsızlık hakkım kaç gün?', Icon: Clock },
  { label: 'Rapor şablonları', question: 'İME rapor şablonlarına nereden ulaşabilirim?', Icon: FileText },
  { label: 'İşletme ve kurallar', question: 'İME yapacağım işletme hangi şartları taşımalı?', Icon: Building2 },
]

type Message =
  | { id: number; role: 'user'; text: string; time: string }
  | { id: number; role: 'bot'; status: 'pending' }
  | { id: number; role: 'bot'; status: 'ok'; question: string; data: ChatResponse }
  | { id: number; role: 'bot'; status: 'error'; text: string; suggestions: FaqItem[] }

const now = () => new Date().toLocaleTimeString('tr-TR', { hour: '2-digit', minute: '2-digit' })

function TemplateCard({ t }: { t: Template }) {
  const ext = t.file_format.toUpperCase()
  const isLink = ext === 'LINK'
  const preview = previewUrl(t)
  const [previewOpen, setPreviewOpen] = useState(false)
  const closePreview = useCallback(() => setPreviewOpen(false), [])
  const label = isLink
    ? 'Web bağlantısı'
    : ext === 'DOCX' || ext === 'DOC'
      ? 'Word belgesi'
      : ext === 'PPTX'
        ? 'PowerPoint sunusu'
        : ext === 'XLSX'
          ? 'Excel tablosu'
          : `${ext} dosyası`
  return (
    <div className="flex flex-wrap items-center gap-3.5 rounded-2xl border border-brand-line bg-gradient-to-r from-brand-soft to-peach px-4 py-3.5">
      <span aria-hidden="true" className="inline-flex size-11 shrink-0 items-center justify-center rounded-xl bg-surface text-base font-extrabold text-brand">
        {isLink ? <ExternalLink size={20} /> : ext.charAt(0)}
      </span>
      <span className="flex min-w-0 flex-[1_1_200px] flex-col">
        <span className="font-semibold text-ink">{t.name}</span>
        <span className="text-[13px] text-muted">{label}</span>
      </span>
      <span className="flex flex-wrap gap-2">
        {preview && (
          <button
            type="button"
            onClick={() => setPreviewOpen(true)}
            className="inline-flex h-11 items-center gap-2 rounded-xl border border-brand-line bg-surface px-4 text-[15px] font-semibold text-brand"
          >
            <Eye size={18} aria-hidden="true" />
            Önizle
            <span className="sr-only">: {t.name}</span>
          </button>
        )}
        <a
          href={t.file_path}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex h-11 items-center gap-2 rounded-xl bg-brand px-4 text-[15px] font-semibold text-brand-ink no-underline"
        >
          {isLink ? <ExternalLink size={18} aria-hidden="true" /> : <Download size={18} aria-hidden="true" />}
          {isLink ? 'Aç' : 'İndir'}
          <span className="sr-only">: {t.name}</span>
        </a>
      </span>
      {previewOpen && preview && <PreviewDialog template={t} src={preview} onClose={closePreview} />}
    </div>
  )
}

function Suggestions({ items }: { items: FaqItem[] }) {
  return (
    <div className="flex flex-col gap-2">
      {items.map((f) => (
        <details key={f.id} className="group rounded-xl border border-line bg-surface px-4 py-3">
          <summary className="cursor-pointer font-medium text-ink">{f.question}</summary>
          <div className="mt-2 text-[15px] text-body">
            <RichText text={f.answer} />
          </div>
        </details>
      ))}
    </div>
  )
}

function BotMessage({ m, active }: { m: Exclude<Message, { role: 'user' }>; active: boolean }) {
  return (
    <article className="flex items-start gap-3">
      <BotAvatar />
      <div className="flex min-w-0 max-w-[720px] flex-1 flex-col gap-2.5">
        {m.status === 'pending' && (
          <div className="w-fit rounded-[6px_18px_18px_18px] border border-line bg-surface px-5 py-4" role="status" aria-label="Cevap hazırlanıyor">
            <span className="flex gap-1.5" aria-hidden="true">
              {[0, 1, 2].map((i) => (
                <i key={i} className="typing-dot size-2 rounded-full bg-brand" style={{ animationDelay: `${i * 0.15}s` }} />
              ))}
            </span>
          </div>
        )}

        {m.status === 'error' && (
          <div className="flex flex-col gap-3 rounded-[6px_18px_18px_18px] border border-line bg-surface px-5 py-4 text-base leading-relaxed">
            <p className={`m-0 flex gap-2 ${m.suggestions.length ? 'text-body' : 'text-danger'}`}>
              <AlertTriangle size={18} className="mt-1 shrink-0" aria-hidden="true" />
              {m.text}
            </p>
            {m.suggestions.length > 0 && <Suggestions items={m.suggestions} />}
          </div>
        )}

        {m.status === 'ok' && (
          <>
            <div className="flex flex-col gap-3 rounded-[6px_18px_18px_18px] border border-line bg-surface px-5 py-4 text-base leading-relaxed text-body">
              <RichText text={m.data.answer} />
              {m.data.templates.filter(isShownTemplate).map((t) => (
                <TemplateCard key={t.file_path} t={t} />
              ))}
              {m.data.sources.length > 0 && (
                <span className="text-[13px] text-muted">
                  Kaynak: {m.data.sources.join(' · ')}
                  {m.data.from_faq && ' · Sıkça sorulan sorulardan'}
                </span>
              )}
              {m.data.forward && <ForwardBox offer={m.data.forward} active={active} />}
            </div>
            <AnswerActions question={m.data.logged_question ?? m.question} answer={m.data.answer} />
          </>
        )}
      </div>
    </article>
  )
}

export function Chat() {
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const history = useRef<HistoryTurn[]>([])
  const nextId = useRef(1)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const closeFeedback = useCallback(() => setFeedbackOpen(false), [])

  // Sayfa kaymaz; yeni mesaj gelince yalnızca mesaj alanı en alta kayar
  useEffect(() => {
    const list = listRef.current
    if (list && messages.length) list.scrollTo({ top: list.scrollHeight, behavior: 'smooth' })
  }, [messages])

  // "/" tuşu soru kutusuna götürür (bir alana yazarken değil)
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      const el = document.activeElement
      if (e.key === '/' && !(el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement)) {
        e.preventDefault()
        inputRef.current?.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  async function ask(question: string) {
    if (busy) return
    setBusy(true)
    const userId = nextId.current++
    const botId = nextId.current++
    setMessages((ms) => [...ms, { id: userId, role: 'user', text: question, time: now() }, { id: botId, role: 'bot', status: 'pending' }])
    let reply: Message
    try {
      const data = await api.chat(question, history.current.slice(-MAX_HISTORY_TURNS))
      history.current.push({ question, answer: data.answer })
      reply = { id: botId, role: 'bot', status: 'ok', question, data }
    } catch (e) {
      const err = e instanceof ApiError ? e : new ApiError('Bir hata oluştu. Lütfen daha sonra tekrar deneyin.', 0)
      reply = { id: botId, role: 'bot', status: 'error', text: err.message, suggestions: err.suggestions }
    }
    setMessages((ms) => ms.map((m) => (m.id === botId ? reply : m)))
    setBusy(false)
    inputRef.current?.focus()
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    const q = input.trim()
    if (!q || busy) return
    setInput('')
    ask(q)
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter gönderir, Shift+Enter yeni satır
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      e.currentTarget.form?.requestSubmit()
    }
  }

  const lastBotId = [...messages].reverse().find((m) => m.role === 'bot')?.id

  const topicButtons = TOPICS.map(({ label, question, Icon }) => (
    <button
      key={label}
      type="button"
      disabled={busy}
      onClick={() => ask(question)}
      className="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-full border border-line-strong bg-surface px-4 text-[15px] font-medium text-ink hover:border-brand disabled:opacity-60"
    >
      <Icon size={18} className="text-brand" aria-hidden="true" />
      {label}
    </button>
  ))

  return (
    <section
      id="sohbet"
      aria-label="Sohbet"
      className="flex h-full min-h-0 min-w-0 flex-col gap-4 rounded-[20px] border border-line bg-surface p-4 shadow-[0_8px_30px_rgba(15,27,61,0.05)] sm:p-5"
    >
      {/* Konuşma başlayınca hazır sorular tek satırlık, yana kayan şerit olur */}
      {messages.length > 0 && <div className="-mx-1 flex shrink-0 gap-2.5 overflow-x-auto px-1 pb-1">{topicButtons}</div>}

      {/* Sayfa kaymaz: karşılama dahil bütün içerik bu alanın içinde kayar */}
      <div
        ref={listRef}
        className={`-mx-2 flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto px-2 ${messages.length ? 'border-t border-line pt-4' : ''}`}
        aria-live="polite"
        aria-relevant="additions"
        tabIndex={0}
        aria-label="Mesajlar"
      >
        {messages.length === 0 && (
          <>
            <div className="flex shrink-0 items-center gap-5 overflow-hidden rounded-[18px] border border-brand-line bg-gradient-to-r from-[var(--hero-from)] via-[var(--hero-via)] to-[var(--hero-to)] px-5 py-6 sm:px-8">
              <div className="flex min-w-0 flex-1 flex-col gap-2.5">
                <h1 className="m-0 text-xl leading-tight font-bold tracking-tight text-ink sm:text-[26px] xl:text-[21px] 2xl:text-[24px]">
                  Merhaba! Başvuru, takvim, kontenjan, devamsızlık ve raporlar hakkında sorularını cevaplayabilirim.
                </h1>
                <p className="m-0 text-[15px] text-body">
                  <strong className="font-semibold text-ink">İşletmede Mesleki Eğitim (İME):</strong> 8. yarıyılın bir işletmede tam zamanlı mesleki uygulamayla geçirildiği eğitim modeli. Cevaplar İME Uygulama Yönergesi, güncel İME takvimi ve bölümün SSS belgesinden gelir.
                </p>
              </div>
              <HeroArt />
            </div>
            <div className="-mt-2 flex shrink-0 flex-wrap gap-2.5">{topicButtons}</div>
          </>
        )}
        {messages.map((m) =>
          m.role === 'user' ? (
            <div key={m.id} className="max-w-[85%] self-end rounded-[18px_18px_6px_18px] border border-brand-line bg-brand-soft px-4 pt-3.5 pb-2.5 text-base leading-relaxed text-ink sm:max-w-[62%]">
              <span className="sr-only">Senin sorun: </span>
              {m.text}
              <span className="mt-1 block text-right text-xs text-muted">{m.time}</span>
            </div>
          ) : (
            <BotMessage key={m.id} m={m} active={m.id === lastBotId} />
          ),
        )}
      </div>

      <form onSubmit={onSubmit} className="shrink-0 rounded-[18px] border border-line-strong bg-surface focus-within:border-brand focus-within:ring-3 focus-within:ring-brand/25 shadow-[0_6px_24px_rgba(15,27,61,0.08)]">
        <label htmlFor="soru" className="sr-only">
          Sorun
        </label>
        <textarea
          id="soru"
          ref={inputRef}
          rows={2}
          maxLength={MAX_CHARS}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Sorunu yaz… (Örn: Devamsızlık sınırı kaç gün? AGNO şartı nedir?)"
          className="block w-full resize-none rounded-[18px] border-0 bg-transparent px-4.5 pt-4 pb-1.5 text-base text-ink outline-none focus-in-parent placeholder:text-muted"
        />
        <div className="flex items-center justify-end gap-3.5 px-2.5 pt-2 pb-2.5">
          <span className="text-[13px] text-muted" aria-live="polite">
            {input.length} / {MAX_CHARS}
          </span>
          <button
            type="submit"
            disabled={busy || !input.trim()}
            className="inline-flex h-11 items-center gap-2 rounded-xl bg-brand px-5 text-[15px] font-semibold text-brand-ink disabled:opacity-50"
          >
            {busy ? 'Cevaplanıyor…' : 'Gönder'}
            <ArrowRight size={18} aria-hidden="true" />
          </button>
        </div>
      </form>
      <p className="m-0 shrink-0 text-center text-[13px] text-muted">
        Bilgilendirme amaçlıdır; resmi kararlar için İME Komisyonu'na başvurun. Ad, numara, not ve ücret bilginizi yazmayın:
        sorular kaydedilir ve yurt dışında (Groq yapay zekâ) işlenir.{' '}
        <button type="button" onClick={() => setFeedbackOpen(true)} className="font-semibold text-brand underline underline-offset-2">
          Geri bildirim ver
        </button>
      </p>
      {feedbackOpen && <GeneralFeedbackDialog onClose={closeFeedback} />}
    </section>
  )
}
