import { Accessibility, X } from 'lucide-react'
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { A11yPanel } from './components/A11yPanel'
import { Chat } from './components/Chat'
import { Header } from './components/Header'
import { ProcessCard } from './components/ProcessCard'
import { FaqCard } from './components/Sidebar'

// Yan sütunların sayfada göründüğü en dar genişlikler (Tailwind lg ve xl)
const FAQ_COLUMN_QUERY = '(min-width: 64rem)'
const CALENDAR_COLUMN_QUERY = '(min-width: 80rem)'

/** Dar ekranda yan sütunlar (SSS, takvim) üst menüdeki düğmelerle pencerede açılır.
 *  Ekran genişleyip sütun sayfada görünür olunca pencere kendiliğinden kapanır. */
function SideDialog({ label, columnQuery, onClose, children }: { label: string; columnQuery: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const media = window.matchMedia(columnQuery)
    const onChange = () => media.matches && onClose()
    onChange()
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [columnQuery, onClose])

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      previous?.focus()
    }
  }, [onClose])
  return (
    <div className="fixed inset-0 z-40 flex flex-col items-center bg-ink/30 p-3" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={label} className="relative flex max-h-full min-h-0 w-full max-w-xl flex-col">
        <button
          type="button"
          onClick={onClose}
          autoFocus
          aria-label="Kapat"
          className="absolute top-3 right-3 z-10 inline-flex size-11 items-center justify-center rounded-xl border border-line-strong bg-surface text-body"
        >
          <X size={18} aria-hidden="true" />
        </button>
        {children}
      </div>
    </div>
  )
}

export default function App() {
  const [a11yOpen, setA11yOpen] = useState(false)
  const [dialog, setDialog] = useState<'faq' | 'calendar' | null>(null)
  const closeA11y = useCallback(() => setA11yOpen(false), [])
  const closeDialog = useCallback(() => setDialog(null), [])

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-bg bg-[radial-gradient(1200px_500px_at_85%_-10%,var(--brand-soft),transparent_60%)] font-sans text-ink">
      <a
        href="#soru"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-xl focus:bg-brand focus:px-4 focus:py-3 focus:text-brand-ink"
      >
        Soru kutusuna geç
      </a>
      <Header onOpenFaq={() => setDialog('faq')} onOpenCalendar={() => setDialog('calendar')} />
      <main className="mx-auto grid min-h-0 w-full max-w-[1600px] flex-1 grid-cols-[minmax(0,1fr)] gap-5 px-3 py-3 sm:px-6 sm:py-5 lg:grid-cols-[280px_minmax(0,1fr)] xl:grid-cols-[300px_minmax(0,1fr)_340px] 2xl:grid-cols-[340px_minmax(0,1fr)_380px]">
        <aside className="hidden min-h-0 min-w-0 lg:flex lg:flex-col" aria-label="Sıkça sorulan sorular">
          <FaqCard />
        </aside>
        <Chat />
        {/* Kart diğer sütunlarla aynı boyda; alttaki boşluk erişilebilirlik düğmesi içeriğin üstüne binmesin diye */}
        <aside className="hidden min-h-0 min-w-0 xl:flex xl:flex-col [&>section]:flex-1 [&>section]:pb-16" aria-label="İME süreci">
          <ProcessCard />
        </aside>
      </main>

      {dialog === 'faq' && (
        <SideDialog label="Sıkça sorulan sorular" columnQuery={FAQ_COLUMN_QUERY} onClose={closeDialog}>
          <FaqCard />
        </SideDialog>
      )}
      {dialog === 'calendar' && (
        <SideDialog label="İME süreci" columnQuery={CALENDAR_COLUMN_QUERY} onClose={closeDialog}>
          <ProcessCard />
        </SideDialog>
      )}

      <button
        type="button"
        onClick={() => setA11yOpen(true)}
        aria-label="Erişilebilirlik ayarları"
        title="Erişilebilirlik"
        className="fixed right-3 bottom-44 z-30 inline-flex size-12 items-center justify-center rounded-full bg-brand text-brand-ink shadow-[0_8px_24px_rgba(47,91,234,0.35)] hover:scale-105 sm:right-5 xl:right-6 xl:bottom-6 xl:size-14"
      >
        <Accessibility size={26} aria-hidden="true" />
      </button>
      <A11yPanel open={a11yOpen} onClose={closeA11y} />
    </div>
  )
}
