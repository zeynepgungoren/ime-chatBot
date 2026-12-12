import { Fragment, type ReactNode } from 'react'

/** Dil modelinin ve SSS'nin metnini güvenle React öğelerine çevirir (HTML kullanılmaz):
 *  yalnızca **kalın**, bağlantı, madde işaretli ("- ", "• ") ve numaralı ("1. ") listeler. */

const TOKEN = /(\*\*.+?\*\*|https?:\/\/[^\s<)"']+[^\s<)"'.,;:!?])/g

function inline(text: string, key: string): ReactNode[] {
  return text.split(TOKEN).map((part, i) => {
    const k = `${key}-${i}`
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={k} className="font-semibold text-ink">{part.slice(2, -2)}</strong>
    }
    if (/^https?:\/\//.test(part)) {
      return (
        <a key={k} href={part} target="_blank" rel="noopener noreferrer" className="break-all font-medium text-brand underline underline-offset-2">
          {part}
        </a>
      )
    }
    return <Fragment key={k}>{part}</Fragment>
  })
}

type Block = { kind: 'p'; text: string } | { kind: 'ul' | 'ol'; start: number; items: string[] }

export function RichText({ text }: { text: string }) {
  const blocks: Block[] = []
  for (const raw of text.trim().split('\n')) {
    const line = raw.trim()
    const bullet = line.match(/^[-•●*]\s+(.*)$/)
    const numbered = line.match(/^(\d{1,2})[.)]\s+(.*)$/)
    if (bullet || numbered) {
      const kind = bullet ? 'ul' : 'ol'
      const last = blocks[blocks.length - 1]
      const item = bullet ? bullet[1] : numbered![2]
      if (last && last.kind === kind) last.items.push(item)
      else blocks.push({ kind, start: numbered ? Number(numbered[1]) : 1, items: [item] })
      continue
    }
    if (!line) continue
    blocks.push({ kind: 'p', text: line })
  }
  return (
    <div className="flex flex-col gap-2.5">
      {blocks.map((b, i) => {
        if (b.kind === 'p') return <p key={i} className="m-0">{inline(b.text, `p${i}`)}</p>
        const items = b.items.map((it, j) => <li key={j}>{inline(it, `l${i}-${j}`)}</li>)
        return b.kind === 'ul' ? (
          <ul key={i} className="m-0 list-disc space-y-1 pl-5">{items}</ul>
        ) : (
          <ol key={i} start={b.start} className="m-0 list-decimal space-y-1 pl-5">{items}</ol>
        )
      })}
    </div>
  )
}
