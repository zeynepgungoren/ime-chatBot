import { Table2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { Summary } from '../api'

type Day = Summary['daily'][number]

const HEIGHT = 220
const PAD = { top: 12, right: 8, bottom: 28, left: 32 }
const GAP = 2 // yığılmış dilimler arasındaki zemin boşluğu

const dayLabel = (iso: string, opts: Intl.DateTimeFormatOptions) => new Date(`${iso}T00:00:00`).toLocaleDateString('tr-TR', opts)

function niceMax(v: number): number {
  if (v <= 4) return 4
  const step = 10 ** Math.floor(Math.log10(v))
  for (const m of [1, 2, 2.5, 5, 10]) if (m * step >= v) return m * step
  return 10 * step
}

/** Günlük soru sayısı: cevaplanan (alt) + cevaplanamayan (üst) yığılmış sütunlar.
 *  Üzerine gelince değerler; "Tablo" düğmesiyle aynı veriler tablo olarak. */
export function DailyChart({ daily }: { daily: Day[] }) {
  const wrap = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(640)
  const [hover, setHover] = useState<number | null>(null)
  const [asTable, setAsTable] = useState(false)

  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(280, entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [asTable])

  const max = niceMax(Math.max(0, ...daily.map((d) => d.total)))
  const plotW = width - PAD.left - PAD.right
  const plotH = HEIGHT - PAD.top - PAD.bottom
  const slot = plotW / Math.max(1, daily.length)
  const barW = Math.max(6, Math.min(28, slot * 0.6))
  const y = (v: number) => PAD.top + plotH - (v / max) * plotH
  const ticks = [0, max / 2, max]
  const labelEvery = slot < 34 ? 2 : 1
  const total = daily.reduce((n, d) => n + d.total, 0)

  const legend = (
    <div className="flex flex-wrap items-center gap-4 text-sm text-body">
      <span className="inline-flex items-center gap-1.5">
        <i className="size-3 rounded-[3px] bg-series-1" aria-hidden="true" /> Cevaplanan
      </span>
      <span className="inline-flex items-center gap-1.5">
        <i className="size-3 rounded-[3px] bg-series-2" aria-hidden="true" /> Cevaplanamayan
      </span>
    </div>
  )

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        {legend}
        <button
          type="button"
          aria-pressed={asTable}
          onClick={() => setAsTable(!asTable)}
          className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-line-strong px-3 text-sm font-medium text-body hover:border-brand hover:text-brand aria-pressed:border-brand aria-pressed:text-brand"
        >
          <Table2 size={16} aria-hidden="true" /> Tablo
        </button>
      </div>

      {asTable ? (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="text-left text-muted">
                <th className="border-b border-line py-2 font-semibold">Gün</th>
                <th className="border-b border-line py-2 text-right font-semibold">Toplam</th>
                <th className="border-b border-line py-2 text-right font-semibold">Cevaplanan</th>
                <th className="border-b border-line py-2 text-right font-semibold">Cevaplanamayan</th>
              </tr>
            </thead>
            <tbody>
              {daily
                .slice()
                .reverse()
                .map((d) => (
                  <tr key={d.date} className="text-body">
                    <td className="border-b border-line py-2">{dayLabel(d.date, { weekday: 'short', day: 'numeric', month: 'short' })}</td>
                    <td className="border-b border-line py-2 text-right tabular-nums">{d.total}</td>
                    <td className="border-b border-line py-2 text-right tabular-nums">{d.answered}</td>
                    <td className="border-b border-line py-2 text-right tabular-nums">{d.unanswered}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div ref={wrap} className="relative" onMouseLeave={() => setHover(null)}>
          <svg width={width} height={HEIGHT} role="img" aria-label={`Son ${daily.length} günde ${total} soru; ayrıntı için Tablo düğmesini kullanın.`} className="block">
            {ticks.map((t) => (
              <g key={t}>
                <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--line)" strokeWidth={1} />
                <text x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--muted)" className="tabular-nums">
                  {Number.isInteger(t) ? t : t.toFixed(1)}
                </text>
              </g>
            ))}
            {daily.map((d, i) => {
              const cx = PAD.left + slot * i + slot / 2
              const x = cx - barW / 2
              const answeredTop = y(d.answered)
              const unansweredTop = y(d.total)
              const base = y(0)
              const r = Math.min(4, barW / 2)
              return (
                <g key={d.date} opacity={hover === null || hover === i ? 1 : 0.45}>
                  {d.answered > 0 && (
                    <path
                      d={roundedTop(x, answeredTop, barW, base - answeredTop, d.unanswered > 0 ? 0 : r)}
                      fill="var(--series-1)"
                    />
                  )}
                  {d.unanswered > 0 && (
                    <path
                      d={roundedTop(x, unansweredTop, barW, Math.max(1, answeredTop - unansweredTop - (d.answered > 0 ? GAP : 0)), r)}
                      fill="var(--series-2)"
                    />
                  )}
                  {i % labelEvery === 0 && (
                    <text x={cx} y={HEIGHT - 8} textAnchor="middle" fontSize={11} fill="var(--muted)">
                      {dayLabel(d.date, { day: 'numeric', month: 'short' })}
                    </text>
                  )}
                  {/* İsabet alanı sütundan geniş: bütün gün dilimi */}
                  <rect x={PAD.left + slot * i} y={PAD.top} width={slot} height={plotH} fill="transparent" onMouseEnter={() => setHover(i)} />
                </g>
              )
            })}
            <line x1={PAD.left} x2={width - PAD.right} y1={y(0)} y2={y(0)} stroke="var(--line-strong)" strokeWidth={1} />
          </svg>
          {hover !== null && daily[hover] && (
            <div
              role="tooltip"
              className="pointer-events-none absolute z-10 min-w-40 rounded-xl border border-line bg-surface px-3 py-2 text-sm shadow-[0_10px_28px_rgba(15,27,61,0.18)]"
              style={{
                left: Math.min(Math.max(PAD.left + slot * hover + slot / 2 - 80, 0), width - 170),
                top: 0,
              }}
            >
              <p className="m-0 mb-1 font-semibold text-ink">{dayLabel(daily[hover].date, { weekday: 'long', day: 'numeric', month: 'long' })}</p>
              <p className="m-0 flex items-center gap-1.5 text-body">
                <i className="size-2.5 rounded-[3px] bg-series-1" aria-hidden="true" /> Cevaplanan: <strong className="ml-auto tabular-nums text-ink">{daily[hover].answered}</strong>
              </p>
              <p className="m-0 flex items-center gap-1.5 text-body">
                <i className="size-2.5 rounded-[3px] bg-series-2" aria-hidden="true" /> Cevaplanamayan:{' '}
                <strong className="ml-auto tabular-nums text-ink">{daily[hover].unanswered}</strong>
              </p>
              <p className="m-0 mt-1 border-t border-line pt-1 text-muted">
                Toplam <strong className="float-right tabular-nums text-ink">{daily[hover].total}</strong>
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

/** Yalnızca üst köşeleri yuvarlatılmış dikdörtgen (sütun tabana oturur). */
function roundedTop(x: number, y: number, w: number, h: number, r: number): string {
  r = Math.min(r, h, w / 2)
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`
}
