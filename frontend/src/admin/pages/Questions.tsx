import { Check, Eye, EyeOff, MessagesSquare, Pencil, RotateCcw, Search, Trash2 } from 'lucide-react'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useAdmin } from '../AdminApp'
import { adminApi, AdminApiError, fmtDate, type Faq, type QuestionLog } from '../api'
import { Button, Card, EmptyState, ErrorNote, Loading, PageHeader, Select, Tag, TextArea, TextInput, useConfirm, useToast } from '../ui'

const PAGE_SIZE = 50
const COMMISSION_SOURCE = 'İME Komisyonu cevabı' // rag_service.COMMISSION_SOURCE

type Filters = { search: string; status: string; faq: string; days: string }
const INITIAL: Filters = { search: '', status: 'all', faq: 'all', days: '30' }

const errText = (e: unknown) => (e instanceof AdminApiError ? e.message : 'Bir hata oluştu.')

export function QuestionsPage() {
  const { faqFilter } = useAdmin()
  const initial: Filters = faqFilter ? { ...INITIAL, faq: faqFilter, days: '3650' } : INITIAL
  const [draft, setDraft] = useState<Filters>(initial)
  const [filters, setFilters] = useState<Filters>(initial)
  const [items, setItems] = useState<QuestionLog[] | null>(null)
  const [total, setTotal] = useState(0)
  const [error, setError] = useState('')
  const [loadingMore, setLoadingMore] = useState(false)

  const load = useCallback(async (f: Filters, offset: number) => {
    const data = await adminApi.questions({ ...f, search: f.search.trim(), limit: String(PAGE_SIZE), offset: String(offset) })
    setTotal(data.total)
    setItems((prev) => (offset && prev ? [...prev, ...data.items] : data.items))
  }, [])

  useEffect(() => {
    setItems(null)
    setError('')
    load(filters, 0).catch((e) => {
      setItems([])
      setError(errText(e))
    })
  }, [filters, load])

  function submit(e: FormEvent) {
    e.preventDefault()
    setFilters({ ...draft })
  }

  // Bir başlık değişince ona bağlı bütün kayıtlar güncellenir
  const applyFaq = (logId: number, faq: Faq) =>
    setItems((all) => all?.map((l) => (l.id === logId || l.faq?.id === faq.id ? { ...l, faq } : l)) ?? null)
  const removeLog = (logId: number, faq: Faq | null) => {
    setItems((all) => all?.filter((l) => l.id !== logId).map((l) => (faq && l.faq?.id === faq.id ? { ...l, faq } : l)) ?? null)
    setTotal((t) => t - 1)
  }

  async function more() {
    if (!items) return
    setLoadingMore(true)
    try {
      await load(filters, items.length)
    } catch (e) {
      setError(errText(e))
    } finally {
      setLoadingMore(false)
    }
  }

  return (
    <>
      <PageHeader
        title="Soru-cevap kayıtları"
        description="Öğrencilerin sorduğu sorular ve botun cevapları. SSS'de görünen cevabı düzenleyebilir, gizleyebilir veya kişisel veri içeren kayıtları silebilirsiniz."
      />

      <Card className="mb-4">
        <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_repeat(3,10.5rem)_auto] xl:items-end">
          <div className="flex flex-col gap-1.5 sm:col-span-2 xl:col-span-1">
            <label htmlFor="q-search" className="text-sm font-semibold text-ink">
              Ara
            </label>
            <div className="relative">
              <Search size={18} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-muted" aria-hidden="true" />
              <TextInput
                id="q-search"
                type="search"
                placeholder="Soru veya cevapta geçen kelime"
                value={draft.search}
                onChange={(e) => setDraft({ ...draft, search: e.target.value })}
                className="pl-10"
              />
            </div>
          </div>
          <FilterSelect id="q-status" label="Durum" value={draft.status} onChange={(v) => setDraft({ ...draft, status: v })}>
            <option value="all">Hepsi</option>
            <option value="answered">Cevaplanan</option>
            <option value="unanswered">Cevaplanamayan</option>
          </FilterSelect>
          <FilterSelect id="q-faq" label="SSS" value={draft.faq} onChange={(v) => setDraft({ ...draft, faq: v })}>
            <option value="all">Hepsi</option>
            <option value="listed">SSS'de görünen</option>
            <option value="awaiting">Onay bekleyen</option>
            <option value="hidden">SSS'de gizli</option>
            <option value="none">SSS'de olmayan</option>
          </FilterSelect>
          <FilterSelect id="q-days" label="Dönem" value={draft.days} onChange={(v) => setDraft({ ...draft, days: v })}>
            <option value="7">Son 7 gün</option>
            <option value="30">Son 30 gün</option>
            <option value="90">Son 90 gün</option>
            <option value="365">Son 1 yıl</option>
            <option value="3650">Tümü</option>
          </FilterSelect>
          <Button type="submit" variant="primary" icon={<Search size={17} aria-hidden="true" />}>
            Filtrele
          </Button>
        </form>
      </Card>

      {error && <div className="mb-3"><ErrorNote>{error}</ErrorNote></div>}
      {!items ? (
        <Loading />
      ) : items.length === 0 ? (
        <Card>
          <EmptyState icon={<MessagesSquare size={26} />} title="Bu filtreye uyan soru yok">
            Dönemi genişletmeyi ya da aramayı değiştirmeyi deneyin.
          </EmptyState>
        </Card>
      ) : (
        <>
          <p className="mt-0 mb-3 text-sm text-muted" aria-live="polite">
            {total} sorudan {items.length} tanesi gösteriliyor.
          </p>
          <ul className="m-0 flex list-none flex-col gap-3 p-0">
            {items.map((log) => (
              <li key={log.id}>
                <LogCard log={log} onFaq={(faq) => applyFaq(log.id, faq)} onDeleted={(faq) => removeLog(log.id, faq)} />
              </li>
            ))}
          </ul>
          {items.length < total && (
            <div className="mt-4 flex justify-center">
              <Button onClick={more} loading={loadingMore}>
                Daha fazla göster
              </Button>
            </div>
          )}
        </>
      )}
    </>
  )
}

function FilterSelect({ id, label, value, onChange, children }: {
  id: string
  label: string
  value: string
  onChange: (v: string) => void
  children: React.ReactNode
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold text-ink">
        {label}
      </label>
      <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {children}
      </Select>
    </div>
  )
}

function StatusTag({ log }: { log: QuestionLog }) {
  const fw = log.forward
  if (log.faq?.sources.includes(COMMISSION_SOURCE)) return <Tag tone="ok">Danışman cevapladı</Tag>
  if (log.is_answered) return <Tag tone="brand">Cevaplandı</Tag>
  if (fw?.status === 'cevaplandi' && fw.answer_channel === 'eposta') return <Tag tone="ok">Danışman e-postayla cevapladı</Tag>
  if (fw?.status === 'bekliyor') return <Tag tone="warn">Cevaplanamadı · danışmana iletildi</Tag>
  return <Tag tone="danger">Cevaplanamadı</Tag>
}

function Sources({ sources }: { sources: string[] }) {
  if (!sources.length) return null
  return <p className="m-0 mt-2 text-[13px] text-muted">Kaynak: {sources.join(' · ')}</p>
}

function LogCard({ log, onFaq, onDeleted }: { log: QuestionLog; onFaq: (f: Faq) => void; onDeleted: (f: Faq | null) => void }) {
  const confirm = useConfirm()
  const { notify } = useToast()
  const { refreshCounts } = useAdmin()
  const [mode, setMode] = useState<'answer' | 'question' | null>(null)
  const [value, setValue] = useState('')
  const [formError, setFormError] = useState('')
  const [busy, setBusy] = useState(false)
  const f = log.faq
  const awaiting = !!f?.awaiting_approval
  const hidden = !!f && !f.is_approved && !awaiting
  const canToggle = !!f || log.is_answered // cevaplanamayan ve başlığı olmayan soru zaten SSS'de yok
  const editLabel = f?.needs_review ? 'Gözden geçir' : !f && !log.is_answered ? 'Cevap yaz' : 'Cevabı düzenle'

  const save = (body: Partial<{ is_approved: boolean; answer: string; question: string }>) =>
    f ? adminApi.updateFaq(f.id, body) : adminApi.openFaqFromLog(log.id, body)

  function startEdit(m: 'answer' | 'question') {
    setMode(m)
    setFormError('')
    // Cevaplanamayan sorunun "bilgi yok" cevabı yerine boş alan
    setValue(m === 'answer' ? (f ? f.answer : log.is_answered ? log.answer : '') : f ? f.question : log.question)
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    const v = value.trim()
    if (!v) return setFormError(mode === 'question' ? 'Soru boş olamaz.' : 'Cevap boş olamaz.')
    setBusy(true)
    try {
      onFaq(await save(mode === 'question' ? { question: v } : { answer: v }))
      setMode(null)
      notify(mode === 'question' ? "SSS'deki soru güncellendi." : "SSS'deki cevap kaydedildi.")
    } catch (err) {
      setFormError(errText(err))
    } finally {
      setBusy(false)
    }
  }

  async function run(action: 'toggle' | 'reject' | 'restore' | 'delete') {
    if (action === 'restore') {
      const ok = await confirm({
        title: 'Botun cevabına dönülsün mü?',
        body: 'Yönetici cevabı silinecek ve cevap güncel belgelerden yeniden üretilecek.',
        confirmLabel: 'Botun cevabına dön',
      })
      if (!ok) return
    }
    if (action === 'delete') {
      const ok = await confirm({
        title: 'Soru kaydı silinsin mi?',
        body: (
          <>
            Bu kayıt ve aynı metni taşıyan geri bildirimler ile kapanmış iletilen sorular kalıcı olarak silinir, geri alınamaz. İsim gibi kişisel veri içeren kayıtlar için kullanın; yalnızca SSS'de görünmesini
            istemiyorsanız <strong>SSS'de gizle</strong> yeterlidir.
          </>
        ),
        confirmLabel: 'Kalıcı olarak sil',
        danger: true,
      })
      if (!ok) return
    }
    setBusy(true)
    try {
      if (action === 'delete') {
        const { faq, copies_deleted, pending_copies } = await adminApi.deleteQuestion(log.id)
        onDeleted(faq)
        refreshCounts()
        const copies = copies_deleted ? ` Aynı metni taşıyan ${copies_deleted} kayıt daha silindi.` : ''
        if (pending_copies) notify(`Soru kaydı silindi.${copies} Aynı soru "Cevap bekleyenler"de duruyor; gerekiyorsa oradan da silin.`, 'error')
        else notify(`Soru kaydı silindi.${copies}`)
        return
      }
      const faq = action === 'restore' ? await adminApi.restoreBotAnswer(f!.id) : await save({ is_approved: action === 'reject' || !f ? false : !f.is_approved })
      onFaq(faq)
      notify(action === 'restore' ? 'Botun cevabına dönüldü.' : faq.is_approved ? "Soru SSS'de gösteriliyor." : "Soru SSS'de gizlendi.")
    } catch (err) {
      notify(errText(err), 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <article className={`rounded-[18px] border bg-surface p-4 sm:p-5 ${hidden ? 'border-dashed border-line-strong opacity-80' : 'border-line'}`}>
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
        <time dateTime={log.created_at}>{fmtDate(log.created_at)}</time>
        <StatusTag log={log} />
      </div>
      <h3 className="mt-2 mb-1 text-base font-bold leading-snug text-ink">{log.question}</h3>
      <p className="m-0 text-[15px] leading-relaxed whitespace-pre-line text-body">{log.answer}</p>
      <Sources sources={log.sources} />

      <div className="mt-3 rounded-2xl bg-bg/70 p-3 text-sm dark:bg-white/[0.03]">
        <div className="flex flex-wrap items-center gap-1.5 text-muted">
          {!f ? (
            <>
              <Tag>SSS'de değil</Tag>
              <span>{log.is_answered ? 'Gece görevi bu soruyu bir başlığa ekler; yeni başlıklar onayınıza sunulur.' : 'Cevaplanamadığı için SSS\'de gösterilmez; cevap yazarsanız eklenir.'}</span>
            </>
          ) : (
            <>
              {f.is_approved ? <Tag tone="ok">SSS'de görünüyor</Tag> : awaiting ? <Tag tone="warn">Onayınızı bekliyor</Tag> : <Tag tone="danger">SSS'de gizli</Tag>}
              {f.is_manual && <Tag tone="brand">Yönetici cevabı</Tag>}
              {f.needs_review && <Tag tone="warn">Gözden geçirin: belge değişti</Tag>}
              {f.is_stale && <Tag tone="warn">Bayat: gece görevi yenileyecek</Tag>}
              {f.ask_count > 1 && <span>· bu başlığa {f.ask_count} soru bağlı</span>}
              {f.is_manual && f.edited_at && <span>· düzenlendi: {fmtDate(f.edited_at)}</span>}
            </>
          )}
        </div>
        {awaiting && (
          <p className="m-0 mt-2 text-body">Bu başlık siz onaylayana kadar yayımlanmaz. Soruda isim gibi kişisel bilgi kalmadığına ve cevabın doğru olduğuna bakın.</p>
        )}
        {f && (awaiting || f.question !== log.question) && (
          <p className="m-0 mt-2 text-body">
            <span className="text-muted">SSS başlığı:</span> {f.question}
          </p>
        )}
        {f && f.answer !== log.answer && (
          <details className="mt-2">
            <summary className="cursor-pointer font-semibold text-brand">SSS'deki cevap{f.is_manual ? ' (yönetici)' : ''}</summary>
            <p className="m-0 mt-1.5 leading-relaxed whitespace-pre-line text-body">{f.answer}</p>
            <Sources sources={f.sources} />
          </details>
        )}
      </div>

      {mode && (
        <form onSubmit={submit} className="mt-3 flex flex-col gap-2">
          <label htmlFor={`edit-${log.id}`} className="text-sm font-semibold text-ink">
            {mode === 'question' ? "SSS'de gösterilecek soru" : "SSS'de gösterilecek cevap"}
          </label>
          {mode === 'question' ? (
            <TextInput id={`edit-${log.id}`} value={value} maxLength={500} autoFocus onChange={(e) => setValue(e.target.value)} />
          ) : (
            <TextArea id={`edit-${log.id}`} value={value} rows={6} maxLength={4000} autoFocus onChange={(e) => setValue(e.target.value)} />
          )}
          {mode === 'question' && <p className="m-0 text-[13px] text-muted">Öğrencinin soru kaydı değişmez; yalnızca SSS'deki başlık değişir.</p>}
          <ErrorNote>{formError}</ErrorNote>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" size="sm" loading={busy}>
              Kaydet
            </Button>
            <Button size="sm" onClick={() => setMode(null)}>
              Vazgeç
            </Button>
          </div>
        </form>
      )}

      {!mode && (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="sm" variant={f?.needs_review || (!f && !log.is_answered) ? 'primary' : 'outline'} icon={<Pencil size={15} aria-hidden="true" />} onClick={() => startEdit('answer')} disabled={busy}>
            {editLabel}
          </Button>
          <Button size="sm" onClick={() => startEdit('question')} disabled={busy}>
            Soruyu düzenle
          </Button>
          {f?.is_manual && (
            <Button size="sm" icon={<RotateCcw size={15} aria-hidden="true" />} onClick={() => run('restore')} disabled={busy}>
              Botun cevabına dön
            </Button>
          )}
          {awaiting && (
            <>
              <Button size="sm" variant="primary" icon={<Check size={15} aria-hidden="true" />} onClick={() => run('toggle')} disabled={busy}>
                Onayla ve yayımla
              </Button>
              <Button size="sm" icon={<EyeOff size={15} aria-hidden="true" />} onClick={() => run('reject')} disabled={busy}>
                Yayımlama
              </Button>
            </>
          )}
          {canToggle && !awaiting && (
            <Button
              size="sm"
              icon={hidden ? <Eye size={15} aria-hidden="true" /> : <EyeOff size={15} aria-hidden="true" />}
              onClick={() => run('toggle')}
              disabled={busy}
            >
              {hidden ? "SSS'de göster" : "SSS'de gizle"}
            </Button>
          )}
          <Button size="sm" variant="danger-outline" icon={<Trash2 size={15} aria-hidden="true" />} onClick={() => run('delete')} disabled={busy} className="sm:ml-auto">
            Sil
          </Button>
        </div>
      )}
    </article>
  )
}
