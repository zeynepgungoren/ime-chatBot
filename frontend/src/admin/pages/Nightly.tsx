import { AlertTriangle, CheckCircle2, MoonStar, Play, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { adminApi, AdminApiError, fmtDate, toDate, type NightlyRun } from '../api'
import { Button, Card, EmptyState, ErrorNote, Loading, PageHeader, Tag, useToast } from '../ui'

const STEP_NAMES: Record<string, string> = {
  saklama_suresi: 'Süresi dolan kayıtlar',
  yonerge: 'Yönerge',
  takvim_ve_sablonlar: 'Takvim ve şablonlar',
  bolum_sss: 'Bölüm SSS belgesi',
  sss: 'SSS',
}

function describeStep(value: unknown): string {
  if (value && typeof value === 'object') return Object.entries(value).map(([k, v]) => `${k}: ${v}`).join(', ')
  return String(value)
}

/** Groq kota hataları gibi ham hata metinlerini anlaşılır bir cümleye çevirir; ham metin ayrıntıda kalır. */
function friendlyError(text: string): string | null {
  if (!/^hata:/i.test(text)) return null
  if (/rate.?limit|429/i.test(text)) {
    if (/per day|RPD|TPD/i.test(text)) return 'Yapay zekâ servisinin günlük kotası doldu. Kalan işler bir sonraki çalışmada (kota yenilenince) yapılır.'
    return 'Yapay zekâ servisinin dakikalık kotası aşıldı. Kalan işler bir sonraki çalışmada yapılır.'
  }
  if (/timeout|timed out|connection/i.test(text)) return 'Yapay zekâ servisine ulaşılamadı. Bir sonraki çalışmada yeniden denenir.'
  return null
}

function duration(run: NightlyRun): string {
  if (!run.finished_at) return 'sürüyor'
  const s = Math.round((toDate(run.finished_at).getTime() - toDate(run.started_at).getTime()) / 1000)
  return s < 60 ? `${s} sn` : `${Math.floor(s / 60)} dk ${s % 60} sn`
}

export function NightlyPage() {
  const { notify } = useToast()
  const [runs, setRuns] = useState<NightlyRun[] | null>(null)
  const [error, setError] = useState('')
  const [starting, setStarting] = useState(false)

  const load = useCallback(() => {
    setError('')
    adminApi.nightlyRuns().then(setRuns, (e) => {
      setRuns([])
      setError(e instanceof AdminApiError ? e.message : 'Yüklenemedi.')
    })
  }, [])
  useEffect(load, [load])

  async function start() {
    setStarting(true)
    try {
      await adminApi.runNightly()
      notify('Görev başlatıldı. Birkaç dakika sonra listeyi yenileyin.', 'info')
    } catch (e) {
      notify(e instanceof AdminApiError ? e.message : 'Başlatılamadı.', 'error')
    } finally {
      window.setTimeout(() => setStarting(false), 5000)
    }
  }

  return (
    <>
      <PageHeader
        title="Gece görevi"
        description="Her gece belgeleri kontrol eder, yeni soruları SSS başlıklarına ekler ve belge değişince eskiyen SSS cevaplarını yeniler. İsterseniz şimdi elle de başlatabilirsiniz."
        actions={
          <>
            <Button onClick={load} icon={<RefreshCw size={17} aria-hidden="true" />}>
              Yenile
            </Button>
            <Button variant="primary" onClick={start} loading={starting} icon={<Play size={17} aria-hidden="true" />}>
              Şimdi çalıştır
            </Button>
          </>
        }
      />
      {error && <div className="mb-3"><ErrorNote>{error}</ErrorNote></div>}
      {!runs ? (
        <Loading />
      ) : runs.length === 0 ? (
        <Card>
          <EmptyState icon={<MoonStar size={26} />} title="Gece görevi henüz hiç çalışmadı" />
        </Card>
      ) : (
        <ol className="m-0 flex list-none flex-col gap-3 p-0">
          {runs.map((r) => {
            const steps = Object.entries(r.report ?? {})
            return (
              <li key={r.id}>
                <article className={`rounded-[18px] border bg-surface p-4 sm:p-5 ${r.has_error ? 'border-l-4 border-line border-l-danger' : 'border-line'}`}>
                  <div className="flex flex-wrap items-center gap-2">
                    {r.has_error ? (
                      <AlertTriangle size={20} className="text-danger" aria-hidden="true" />
                    ) : (
                      <CheckCircle2 size={20} className="text-ok" aria-hidden="true" />
                    )}
                    <h3 className="m-0 text-base font-bold text-ink">{fmtDate(r.started_at)}</h3>
                    {r.has_error ? <Tag tone="danger">Hatalı</Tag> : r.finished_at ? <Tag tone="ok">Başarılı</Tag> : <Tag tone="brand">Çalışıyor</Tag>}
                    <Tag>{r.trigger === 'elle' ? 'Elle' : 'Zamanlayıcı'}</Tag>
                    <span className="text-[13px] text-muted">süre: {duration(r)}</span>
                  </div>
                  {steps.length > 0 && (
                    <dl className="m-0 mt-3 grid gap-x-4 gap-y-1.5 rounded-2xl bg-bg/70 p-3 text-sm dark:bg-white/[0.03] sm:grid-cols-[max-content_minmax(0,1fr)]">
                      {steps.map(([k, v]) => (
                        <div key={k} className="contents">
                          <dt className="font-semibold text-ink">{STEP_NAMES[k] ?? k}</dt>
                          <StepValue text={describeStep(v)} />
                        </div>
                      ))}
                    </dl>
                  )}
                </article>
              </li>
            )
          })}
        </ol>
      )}
    </>
  )
}

function StepValue({ text }: { text: string }) {
  const friendly = friendlyError(text)
  if (!friendly) return <dd className="m-0 break-words text-body">{text}</dd>
  return (
    <dd className="m-0 text-body">
      <span className="text-danger">{friendly}</span>
      <details className="mt-1">
        <summary className="cursor-pointer text-[13px] text-muted">Teknik ayrıntı</summary>
        <p className="m-0 mt-1 font-mono text-xs break-words text-muted">{text}</p>
      </details>
    </dd>
  )
}
