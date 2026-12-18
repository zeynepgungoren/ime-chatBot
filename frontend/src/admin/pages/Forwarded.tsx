import { CheckCircle2, Inbox, Mail, MailX, Send, Trash2, XCircle } from 'lucide-react'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useAdmin } from '../AdminApp'
import { adminApi, AdminApiError, fmtDate, fmtRelative, type Forward } from '../api'
import { Button, Card, EmptyState, ErrorNote, Loading, PageHeader, Segmented, Tag, TextArea, useConfirm, useToast } from '../ui'

type Status = Forward['status']
const EMPTY: Record<Status, string> = {
  bekliyor: 'Cevap bekleyen soru yok',
  cevaplandi: 'Henüz cevaplanan soru yok',
  kapatildi: 'Kapatılan soru yok',
}
const errText = (e: unknown) => (e instanceof AdminApiError ? e.message : 'Bir hata oluştu.')

export function ForwardedPage() {
  const { counts, refreshCounts } = useAdmin()
  const [status, setStatus] = useState<Status>('bekliyor')
  const [items, setItems] = useState<Forward[] | null>(null)
  const [error, setError] = useState('')

  const load = useCallback((s: Status) => {
    setItems(null)
    setError('')
    adminApi.forwarded(s).then(setItems, (e) => {
      setItems([])
      setError(errText(e))
    })
  }, [])

  useEffect(() => load(status), [status, load])

  const remove = (id: number) => {
    setItems((all) => all?.filter((f) => f.id !== id) ?? null)
    refreshCounts()
  }
  const replace = (f: Forward) => setItems((all) => all?.map((x) => (x.id === f.id ? f : x)) ?? null)

  return (
    <>
      <PageHeader
        title="Cevap bekleyenler"
        description="Botun cevaplayamadığı ve öğrencinin danışmana ilettiği sorular. Genel bir cevabı SSS'de yayımlayabilir ya da kişisel cevabı yalnızca öğrenciye e-postayla gönderebilirsiniz."
      />
      <div className="mb-4">
        <Segmented
          label="Durum"
          value={status}
          onChange={setStatus}
          options={[
            { value: 'bekliyor', label: <>Bekleyen{counts.forwarded ? <span className="rounded-full bg-danger px-1.5 text-xs font-bold text-white">{counts.forwarded}</span> : null}</> },
            { value: 'cevaplandi', label: 'Cevaplanan' },
            { value: 'kapatildi', label: 'Kapatılan' },
          ]}
        />
      </div>
      {error && <div className="mb-3"><ErrorNote>{error}</ErrorNote></div>}
      {!items ? (
        <Loading />
      ) : items.length === 0 ? (
        <Card>
          <EmptyState icon={status === 'bekliyor' ? <CheckCircle2 size={26} /> : <Inbox size={26} />} title={EMPTY[status]}>
            {status === 'bekliyor' ? 'Yeni bir soru iletildiğinde burada görünür ve size e-postayla haber verilir.' : undefined}
          </EmptyState>
        </Card>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-3 p-0">
          {items.map((f) => (
            <li key={f.id}>
              <ForwardCard f={f} onRemoved={() => remove(f.id)} onChanged={replace} />
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

function ForwardCard({ f, onRemoved, onChanged }: { f: Forward; onRemoved: () => void; onChanged: (f: Forward) => void }) {
  const confirm = useConfirm()
  const { notify } = useToast()
  const [answering, setAnswering] = useState(false)
  const [busy, setBusy] = useState(false)
  const pending = f.status === 'bekliyor'

  async function act(kind: 'close' | 'delete' | 'resend') {
    if (kind === 'close') {
      const ok = await confirm({
        title: 'Soru cevaplanmadan kapatılsın mı?',
        body: 'Öğrenciye bilgi gönderilmez ve e-posta adresi silinir.',
        confirmLabel: 'Kapat',
      })
      if (!ok) return
    }
    if (kind === 'delete') {
      const ok = await confirm({
        title: 'İletilen soru silinsin mi?',
        body: f.faq
          ? "SSS'de yayımlanan cevap silinmez; SSS'den kaldırmak için Soru-cevap kayıtları bölümünde \"SSS'de gizle\"yi kullanın."
          : 'Soru kalıcı olarak silinir. Öğrenciye bilgi gönderilmez.',
        confirmLabel: 'Sil',
        danger: true,
      })
      if (!ok) return
    }
    setBusy(true)
    try {
      if (kind === 'delete') {
        await adminApi.deleteForward(f.id)
        onRemoved()
        notify('Soru silindi.')
      } else if (kind === 'close') {
        await adminApi.closeForward(f.id)
        onRemoved()
        notify('Soru kapatıldı.')
      } else {
        const updated = await adminApi.resendForwardEmail(f.id)
        onChanged(updated)
        notify(updated.email_sent_at ? 'E-posta gönderildi.' : `E-posta yine gönderilemedi: ${updated.email_error ?? ''}`, updated.email_sent_at ? 'ok' : 'error')
      }
    } catch (e) {
      notify(errText(e), 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <article className={`rounded-[18px] border bg-surface p-4 sm:p-5 ${pending ? 'border-l-4 border-line border-l-danger' : 'border-line'}`}>
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
        <time dateTime={f.created_at} title={fmtDate(f.created_at)}>
          {fmtRelative(f.created_at)}
        </time>
        {pending ? <Tag tone="danger">Cevap bekliyor</Tag> : f.status === 'cevaplandi' ? <Tag tone="ok">Cevaplandı</Tag> : <Tag>Kapatıldı</Tag>}
        {f.answered_at && <span>· cevap: {fmtDate(f.answered_at)}</span>}
      </div>
      <h3 className="mt-2 mb-2 text-base font-bold leading-snug whitespace-pre-line text-ink">{f.question}</h3>

      <EmailLine f={f} busy={busy} onResend={() => act('resend')} />
      <AnswerBox f={f} />

      {answering ? (
        <AnswerForm
          f={f}
          onCancel={() => setAnswering(false)}
          onDone={(updated, channel) => {
            onRemoved()
            notify(
              channel === 'eposta'
                ? "Cevap öğrenciye e-postayla gönderildi (SSS'de yayımlanmadı)."
                : updated.email_sent_at
                  ? "Cevap SSS'de yayımlandı ve öğrenciye e-postayla gönderildi."
                  : !updated.email_error
                    ? "Cevap SSS'de yayımlandı. (Öğrenci e-posta bırakmadığı için e-posta gönderilmedi.)"
                    : `Cevap SSS'de yayımlandı. E-posta gönderilemedi: ${updated.email_error}. "Cevaplanan" listesinden yeniden deneyebilirsiniz.`,
              updated.email_error ? 'error' : 'ok',
            )
          }}
        />
      ) : (
        <div className="mt-3 flex flex-wrap gap-2">
          {pending && (
            <>
              <Button size="sm" variant="primary" icon={<Send size={15} aria-hidden="true" />} onClick={() => setAnswering(true)} disabled={busy}>
                Cevapla
              </Button>
              <Button size="sm" icon={<XCircle size={15} aria-hidden="true" />} onClick={() => act('close')} disabled={busy}>
                Cevaplamadan kapat
              </Button>
            </>
          )}
          <Button size="sm" variant="danger-outline" icon={<Trash2 size={15} aria-hidden="true" />} onClick={() => act('delete')} disabled={busy} className="sm:ml-auto">
            Sil
          </Button>
        </div>
      )}
    </article>
  )
}

function EmailLine({ f, busy, onResend }: { f: Forward; busy: boolean; onResend: () => void }) {
  if (f.status === 'bekliyor') {
    return (
      <p className="m-0 flex items-center gap-1.5 text-sm text-muted">
        {f.email ? <Mail size={15} aria-hidden="true" /> : <MailX size={15} aria-hidden="true" />}
        {f.email ? <>Öğrencinin e-postası: <span className="text-body">{f.email}</span></> : 'Öğrenci e-posta bırakmadı'}
      </p>
    )
  }
  if (f.email_sent_at)
    return (
      <p className="m-0 flex flex-wrap items-center gap-1.5 text-sm text-muted">
        <Tag tone="ok">E-posta gönderildi</Tag> {fmtDate(f.email_sent_at)}
      </p>
    )
  if (f.email_error)
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
        <Tag tone="danger">E-posta gönderilemedi</Tag> <span>{f.email_error}</span>
        {f.email && (
          <Button size="sm" onClick={onResend} loading={busy}>
            Yeniden gönder
          </Button>
        )}
      </div>
    )
  return null
}

function AnswerBox({ f }: { f: Forward }) {
  if (f.status !== 'cevaplandi') return null
  if (f.answer_channel === 'eposta')
    return (
      <div className="mt-3 rounded-2xl bg-bg/70 p-3 text-sm text-muted dark:bg-white/[0.03]">
        <Tag>Kişisel cevap</Tag> Yalnızca öğrenciye e-postayla gönderildi; SSS'de yayımlanmadı, bot kullanmaz ve metni saklanmaz.
      </div>
    )
  const answer = f.faq ? f.faq.answer : (f.answer ?? '')
  return (
    <div className="mt-3 rounded-2xl bg-bg/70 p-3 text-sm dark:bg-white/[0.03]">
      <p className="m-0 flex flex-wrap items-center gap-1.5 text-muted">
        <Tag tone="ok">SSS'de yayımlandı</Tag>
        {f.faq && <span>Soru: {f.faq.question}</span>}
      </p>
      <p className="m-0 mt-2 leading-relaxed whitespace-pre-line text-body">{answer}</p>
    </div>
  )
}

function AnswerForm({ f, onCancel, onDone }: { f: Forward; onCancel: () => void; onDone: (f: Forward, channel: 'sss' | 'eposta') => void }) {
  const [answer, setAnswer] = useState('')
  const [question, setQuestion] = useState(f.question)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<'sss' | 'eposta' | null>(null)

  async function send(channel: 'sss' | 'eposta', e?: FormEvent) {
    e?.preventDefault()
    setError('')
    const a = answer.trim()
    const q = question.trim()
    if (!a) return setError('Cevap boş olamaz.')
    if (channel === 'eposta' && !f.email)
      return setError("Öğrenci e-posta adresi bırakmadığı için cevap gönderilemez. Cevabı SSS'de yayımlayabilir veya soruyu silebilirsiniz.")
    if (channel === 'sss' && !q) return setError("SSS'de görünecek soru boş olamaz.")
    setBusy(channel)
    try {
      onDone(await adminApi.answerForward(f.id, a, q, channel), channel)
    } catch (err) {
      setError(errText(err))
      setBusy(null)
    }
  }

  return (
    <form onSubmit={(e) => send('sss', e)} className="mt-4 flex flex-col gap-3 border-t border-line pt-4">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`fwa-${f.id}`} className="text-sm font-semibold text-ink">
          Cevap
        </label>
        <TextArea id={`fwa-${f.id}`} rows={5} maxLength={4000} value={answer} autoFocus onChange={(e) => setAnswer(e.target.value)} />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`fwq-${f.id}`} className="text-sm font-semibold text-ink">
          SSS'de görünecek soru <span className="font-normal text-muted">(yalnızca SSS'de yayımlarken)</span>
        </label>
        <TextArea id={`fwq-${f.id}`} rows={2} maxLength={500} value={question} onChange={(e) => setQuestion(e.target.value)} />
      </div>
      <div className="grid gap-2 text-[13px] leading-relaxed text-muted sm:grid-cols-2">
        <p className="m-0 rounded-xl bg-brand-soft/60 p-3 dark:bg-white/[0.03]">
          <strong className="text-ink">SSS'de yayımla:</strong> herkesin görebileceği genel cevaplar için. Bot aynı soruda bu cevabı kullanır; öğrenci e-posta
          bıraktıysa ona da gönderilir.
        </p>
        <p className="m-0 rounded-xl bg-brand-soft/60 p-3 dark:bg-white/[0.03]">
          <strong className="text-ink">E-postayla cevapla:</strong> kişisel cevaplar için. Yalnızca öğrenciye gider; SSS'de yayımlanmaz, bot kullanmaz, metni
          saklanmaz. {f.email ? '' : 'Bu öğrenci e-posta bırakmadı.'}
        </p>
      </div>
      <ErrorNote>{error}</ErrorNote>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" size="sm" loading={busy === 'sss'} disabled={!!busy}>
          SSS'de yayımla
        </Button>
        <Button size="sm" icon={<Mail size={15} aria-hidden="true" />} onClick={() => send('eposta')} loading={busy === 'eposta'} disabled={!!busy || !f.email}>
          E-postayla cevapla
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel} disabled={!!busy}>
          Vazgeç
        </Button>
      </div>
    </form>
  )
}
