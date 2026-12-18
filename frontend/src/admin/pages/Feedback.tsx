import { CheckCheck, Flag, MailCheck, MessageSquareText, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { useAdmin } from '../AdminApp'
import { adminApi, AdminApiError, fmtDate, fmtRelative, type Feedback } from '../api'
import { Button, Card, EmptyState, ErrorNote, Loading, PageHeader, Segmented, Tag, useConfirm, useToast } from '../ui'

const errText = (e: unknown) => (e instanceof AdminApiError ? e.message : 'Bir hata oluştu.')

export function FeedbackPage() {
  const { counts, refreshCounts } = useAdmin()
  const { notify } = useToast()
  const [filter, setFilter] = useState<'unread' | 'all'>('unread')
  const [items, setItems] = useState<Feedback[] | null>(null)
  const [error, setError] = useState('')
  const [markingAll, setMarkingAll] = useState(false)

  const load = useCallback((f: 'unread' | 'all') => {
    setItems(null)
    setError('')
    adminApi.feedback(f === 'unread').then(setItems, (e) => {
      setItems([])
      setError(errText(e))
    })
  }, [])

  useEffect(() => load(filter), [filter, load])

  async function markAll() {
    setMarkingAll(true)
    try {
      const r = await adminApi.markAllFeedback()
      notify(r.updated ? `${r.updated} geri bildirim okundu olarak işaretlendi.` : 'Okunmamış geri bildirim yok.', r.updated ? 'ok' : 'info')
      refreshCounts()
      load(filter)
    } catch (e) {
      notify(errText(e), 'error')
    } finally {
      setMarkingAll(false)
    }
  }

  return (
    <>
      <PageHeader
        title="Geri bildirimler"
        description="Öğrencilerin bildirdiği hatalı cevaplar ve genel görüşler. Yeni bildirimler size e-postayla da gönderilir (mesai saatlerinde)."
        actions={
          <Button onClick={markAll} loading={markingAll} disabled={!counts.feedback} icon={<CheckCheck size={17} aria-hidden="true" />}>
            Tümünü okundu yap
          </Button>
        }
      />
      <div className="mb-4">
        <Segmented
          label="Gösterilecekler"
          value={filter}
          onChange={setFilter}
          options={[
            { value: 'unread', label: <>Okunmamış{counts.feedback ? <span className="rounded-full bg-danger px-1.5 text-xs font-bold text-white">{counts.feedback}</span> : null}</> },
            { value: 'all', label: 'Tümü' },
          ]}
        />
      </div>
      {error && <div className="mb-3"><ErrorNote>{error}</ErrorNote></div>}
      {!items ? (
        <Loading />
      ) : items.length === 0 ? (
        <Card>
          <EmptyState icon={<MessageSquareText size={26} />} title={filter === 'unread' ? 'Okunmamış geri bildirim yok' : 'Henüz geri bildirim yok'} />
        </Card>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-3 p-0">
          {items.map((f) => (
            <li key={f.id}>
              <FeedbackCard
                f={f}
                onChanged={(u) => {
                  refreshCounts()
                  setItems((all) => (filter === 'unread' && u.read_at ? all?.filter((x) => x.id !== u.id) : all?.map((x) => (x.id === u.id ? u : x))) ?? null)
                }}
                onRemoved={() => {
                  refreshCounts()
                  setItems((all) => all?.filter((x) => x.id !== f.id) ?? null)
                }}
              />
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

function FeedbackCard({ f, onChanged, onRemoved }: { f: Feedback; onChanged: (f: Feedback) => void; onRemoved: () => void }) {
  const confirm = useConfirm()
  const { notify } = useToast()
  const [busy, setBusy] = useState(false)
  const isError = f.rating === 'hata'
  const unread = !f.read_at

  async function toggleRead() {
    setBusy(true)
    try {
      onChanged(await adminApi.markFeedback(f.id, unread))
    } catch (e) {
      notify(errText(e), 'error')
      setBusy(false)
    }
    setBusy(false)
  }

  async function remove() {
    if (!(await confirm({ title: 'Geri bildirim silinsin mi?', body: 'Kalıcı olarak silinir.', confirmLabel: 'Sil', danger: true }))) return
    setBusy(true)
    try {
      await adminApi.deleteFeedback(f.id)
      onRemoved()
      notify('Geri bildirim silindi.')
    } catch (e) {
      notify(errText(e), 'error')
      setBusy(false)
    }
  }

  return (
    <article className={`rounded-[18px] border bg-surface p-4 sm:p-5 ${unread ? 'border-l-4 border-line border-l-brand' : 'border-line'}`}>
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
        <time dateTime={f.created_at} title={fmtDate(f.created_at)}>
          {fmtRelative(f.created_at)}
        </time>
        {isError ? (
          <Tag tone="danger" icon={<Flag size={12} aria-hidden="true" />}>
            Hata bildirimi
          </Tag>
        ) : (
          <Tag tone="brand">Genel geri bildirim</Tag>
        )}
        {f.reason_label && <Tag tone="warn">{f.reason_label}</Tag>}
        {unread && <Tag tone="brand">Yeni</Tag>}
        <span className="inline-flex items-center gap-1">
          <MailCheck size={14} aria-hidden="true" /> {f.notified_at ? 'e-postayla bildirildi' : 'e-posta bekliyor'}
        </span>
      </div>

      {f.comment ? (
        <p className="mt-2 mb-0 text-[15px] leading-relaxed whitespace-pre-line text-ink">{f.comment}</p>
      ) : (
        isError && <p className="mt-2 mb-0 text-sm text-muted italic">Açıklama yazılmadı.</p>
      )}

      {isError && (
        <div className="mt-3 grid gap-3 rounded-2xl bg-bg/70 p-3 text-sm dark:bg-white/[0.03] md:grid-cols-2">
          <div>
            <p className="m-0 mb-1 text-xs font-bold tracking-wide text-muted uppercase">Öğrencinin sorusu</p>
            <p className="m-0 font-semibold text-ink">{f.question || '—'}</p>
          </div>
          <div>
            <p className="m-0 mb-1 text-xs font-bold tracking-wide text-muted uppercase">Botun cevabı</p>
            <p className="m-0 leading-relaxed whitespace-pre-line text-body">{f.answer || '—'}</p>
          </div>
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        <Button size="sm" variant={unread ? 'primary' : 'outline'} onClick={toggleRead} disabled={busy} icon={unread ? <CheckCheck size={15} aria-hidden="true" /> : undefined}>
          {unread ? 'Okundu' : 'Okunmadı yap'}
        </Button>
        <Button size="sm" variant="danger-outline" icon={<Trash2 size={15} aria-hidden="true" />} onClick={remove} disabled={busy} className="sm:ml-auto">
          Sil
        </Button>
      </div>
    </article>
  )
}
