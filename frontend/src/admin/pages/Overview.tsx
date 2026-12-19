import { AlertTriangle, ArrowRight, CheckCircle2, CircleHelp, Inbox, ListChecks, MessageSquareText, MoonStar, ShieldAlert } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { useAdmin, type PageKey } from '../AdminApp'
import { adminApi, AdminApiError, fmtRelative, type Summary } from '../api'
import { Card, ErrorNote, Loading, PageHeader } from '../ui'
import { DailyChart } from './DailyChart'

export function OverviewPage() {
  const { user, go } = useAdmin()
  const [data, setData] = useState<Summary | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    adminApi.summary(14).then(setData, (e) => setError(e instanceof AdminApiError ? e.message : 'Yüklenemedi.'))
  }, [])

  const firstName = user.name.split(/\s+/)[0]
  if (error) return <ErrorNote>{error}</ErrorNote>
  if (!data) return <Loading />

  const q = data.questions
  const rate = q.total ? Math.round((q.answered / q.total) * 100) : 0
  const run = data.last_nightly_run
  const last14 = data.daily.reduce((n, d) => n + d.total, 0)

  // Yapılacaklar: yöneticinin bakması gereken işler, en önemlisi önce
  const todos: { key: string; icon: ReactNode; text: ReactNode; page: PageKey; filter?: string; tone: 'danger' | 'warn' | 'brand' }[] = []
  if (data.forwarded_pending)
    todos.push({
      key: 'fw',
      icon: <Inbox size={20} />,
      text: <><strong>{data.forwarded_pending}</strong> öğrenci sorusu cevabınızı bekliyor</>,
      page: 'forwarded',
      tone: 'danger',
    })
  if (data.feedback_unread)
    todos.push({
      key: 'fb',
      icon: <MessageSquareText size={20} />,
      text: <><strong>{data.feedback_unread}</strong> okunmamış hata bildirimi / geri bildirim</>,
      page: 'feedback',
      tone: 'warn',
    })
  if (data.faq.awaiting)
    todos.push({
      key: 'faq',
      icon: <ListChecks size={20} />,
      text: <><strong>{data.faq.awaiting}</strong> yeni SSS başlığı onayınızı bekliyor</>,
      page: 'questions',
      filter: 'awaiting',
      tone: 'warn',
    })
  if (run?.has_error)
    todos.push({ key: 'nr', icon: <AlertTriangle size={20} />, text: 'Son gece görevi hata verdi', page: 'nightly', tone: 'danger' })
  if (!user.totp_enabled)
    todos.push({
      key: '2fa',
      icon: <ShieldAlert size={20} />,
      text: 'Hesabınızda doğrulama uygulaması (iki adımlı giriş) kapalı',
      page: 'users',
      tone: 'brand',
    })

  return (
    <>
      <PageHeader title={`Merhaba ${firstName}`} description="İME Asistanı'nın genel durumu ve bakmanız gereken işler." />

      <Card className="mb-5">
        <h2 className="mt-0 mb-3 text-lg font-bold text-ink">Yapılacaklar</h2>
        {todos.length ? (
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {todos.map((t) => (
              <li key={t.key}>
                <button
                  type="button"
                  onClick={() => go(t.page, t.filter)}
                  className="group flex w-full items-center gap-3 rounded-2xl border border-line px-4 py-3 text-left text-[15px] text-ink transition hover:border-brand"
                >
                  <span
                    className={`inline-flex size-10 shrink-0 items-center justify-center rounded-xl ${
                      t.tone === 'danger' ? 'bg-danger/10 text-danger' : t.tone === 'warn' ? 'bg-warn-bg text-warn-ink' : 'bg-brand-soft text-brand'
                    }`}
                    aria-hidden="true"
                  >
                    {t.icon}
                  </span>
                  <span className="flex-1">{t.text}</span>
                  <ArrowRight size={18} className="text-muted transition group-hover:translate-x-0.5 group-hover:text-brand" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="m-0 flex items-center gap-2 text-[15px] text-ok">
            <CheckCircle2 size={20} aria-hidden="true" /> Bekleyen bir iş yok.
          </p>
        )}
      </Card>

      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Toplam soru" value={q.total} sub={`son 14 günde ${last14}`} />
        <Stat label="Cevaplanma oranı" value={`%${rate}`} sub={`${q.answered} cevaplandı · ${q.unanswered} cevaplanamadı`} warn={q.total > 0 && rate < 70} />
        <Stat label="SSS başlığı" value={data.faq.total} sub={data.faq.hidden ? `${data.faq.hidden} tanesi gizli` : 'hepsi görünür'} onClick={() => go('questions')} />
        <Stat
          label="Son gece görevi"
          value={run ? (run.has_error ? 'Hatalı' : 'Başarılı') : '—'}
          sub={data.nightly_running ? 'şu an çalışıyor' : run ? fmtRelative(run.started_at) : 'henüz çalışmadı'}
          warn={!!run?.has_error}
          onClick={() => go('nightly')}
          icon={<MoonStar size={16} aria-hidden="true" />}
        />
      </div>

      <Card>
        <div className="mb-1 flex items-center gap-2">
          <CircleHelp size={18} className="text-brand" aria-hidden="true" />
          <h2 className="m-0 text-lg font-bold text-ink">Son 14 günde sorulan sorular</h2>
        </div>
        <p className="mt-0 mb-4 text-sm text-muted">Cevaplanamayan sorular danışmana iletilebilir; sık tekrarlananları SSS'ye eklemek için Soru-cevap kayıtları bölümüne bakın.</p>
        <DailyChart daily={data.daily} />
      </Card>
    </>
  )
}

function Stat({ label, value, sub, warn, onClick, icon }: {
  label: string
  value: ReactNode
  sub: string
  warn?: boolean
  onClick?: () => void
  icon?: ReactNode
}) {
  const body = (
    <>
      <span className="flex items-center gap-1.5 text-sm text-muted">
        {icon}
        {label}
      </span>
      <span className={`mt-1 block text-[28px] leading-tight font-extrabold tracking-tight tabular-nums ${warn ? 'text-danger' : 'text-ink'}`}>{value}</span>
      <span className="mt-1 block text-[13px] text-muted">{sub}</span>
    </>
  )
  const cls = `flex flex-col items-start justify-start rounded-[18px] border bg-surface p-4 text-left shadow-[0_8px_30px_rgba(15,27,61,0.04)] ${warn ? 'border-danger/40' : 'border-line'}`
  return onClick ? (
    <button type="button" onClick={onClick} className={`${cls} transition hover:border-brand`}>
      {body}
    </button>
  ) : (
    <div className={cls}>{body}</div>
  )
}
