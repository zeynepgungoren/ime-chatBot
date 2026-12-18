import { ExternalLink, X } from 'lucide-react'
import { useEffect, useRef } from 'react'
import type { Template } from '../utils/api'

/** Belgeyi sayfa içinde, görüntüleyicinin adresiyle (previewUrl) gösteren pencere. */
export function PreviewDialog({ template, src, onClose }: { template: Template; src: string; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      previous?.focus()
    }
  }, [onClose])

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-2 sm:p-6"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="preview-title"
        className="flex h-full max-h-[900px] w-full max-w-5xl flex-col overflow-hidden rounded-[20px] bg-surface shadow-2xl"
      >
        <div className="flex items-center gap-3 border-b border-line px-4 py-3">
          <h2 id="preview-title" className="m-0 min-w-0 flex-1 truncate text-base font-bold text-ink">
            {template.name}
          </h2>
          <a
            href={template.file_path}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-10 items-center gap-2 rounded-xl border border-line-strong px-3 text-sm font-semibold text-body no-underline"
          >
            <ExternalLink size={16} aria-hidden="true" />
            <span className="hidden sm:inline">Yeni sekmede aç</span>
            <span className="sr-only sm:hidden">Yeni sekmede aç</span>
          </a>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Önizlemeyi kapat"
            className="inline-flex size-10 items-center justify-center rounded-xl border border-line-strong text-body"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>
        <iframe
          src={src}
          title={`${template.name} önizlemesi`}
          className="min-h-0 w-full flex-1 border-0 bg-white"
          referrerPolicy="no-referrer"
        />
      </div>
    </div>
  )
}
