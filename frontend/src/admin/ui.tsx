/** Yönetici panelinin ortak parçaları: düğme, kart, etiket, bildirim (toast), onay penceresi. */
import { AlertTriangle, Check, Info, Loader2, X } from 'lucide-react'
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from 'react'

// ------------------------------------------------------------------ düğme

type Variant = 'primary' | 'outline' | 'ghost' | 'danger' | 'danger-outline'
const VARIANTS: Record<Variant, string> = {
  primary: 'bg-brand text-brand-ink hover:brightness-110 border border-transparent',
  outline: 'border border-line-strong bg-surface text-ink hover:border-brand hover:text-brand',
  ghost: 'border border-transparent text-body hover:bg-brand-soft hover:text-brand',
  danger: 'border border-transparent bg-danger text-white hover:brightness-110',
  'danger-outline': 'border border-line-strong bg-surface text-danger hover:border-danger',
}

export function Button({
  variant = 'outline',
  size = 'md',
  loading = false,
  icon,
  children,
  className = '',
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant
  size?: 'sm' | 'md'
  loading?: boolean
  icon?: ReactNode
}) {
  const sizing = size === 'sm' ? 'h-9 px-3 text-sm gap-1.5 rounded-lg' : 'h-11 px-4 text-[15px] gap-2 rounded-xl'
  return (
    <button
      type="button"
      {...rest}
      disabled={rest.disabled || loading}
      className={`inline-flex shrink-0 items-center justify-center font-semibold transition disabled:cursor-not-allowed disabled:opacity-60 ${sizing} ${VARIANTS[variant]} ${className}`}
    >
      {loading ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : icon}
      {children}
    </button>
  )
}

// ------------------------------------------------------------- kart, etiket

export function Card({ children, className = '' }: { children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-[20px] border border-line bg-surface p-5 shadow-[0_8px_30px_rgba(15,27,61,0.05)] sm:p-6 ${className}`}>
      {children}
    </section>
  )
}

type Tone = 'neutral' | 'brand' | 'ok' | 'warn' | 'danger'
const TONES: Record<Tone, string> = {
  neutral: 'bg-line/70 text-body',
  brand: 'bg-brand-soft text-brand',
  ok: 'bg-ok/12 text-ok',
  warn: 'bg-warn-bg text-warn-ink',
  danger: 'bg-danger/10 text-danger',
}

export function Tag({ tone = 'neutral', children, icon }: { tone?: Tone; children: ReactNode; icon?: ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONES[tone]}`}>
      {icon}
      {children}
    </span>
  )
}

export function CountBadge({ count }: { count: number }) {
  if (!count) return null
  return (
    <span className="ml-auto inline-flex min-w-6 items-center justify-center rounded-full bg-danger px-1.5 text-xs leading-6 font-bold text-white">
      {count > 99 ? '99+' : count}
    </span>
  )
}

export function PageHeader({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="m-0 text-2xl font-extrabold tracking-tight text-ink">{title}</h1>
        {description && <p className="mt-1 mb-0 max-w-3xl text-[15px] leading-relaxed text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
      <span className="inline-flex size-14 items-center justify-center rounded-2xl bg-brand-soft text-brand" aria-hidden="true">
        {icon}
      </span>
      <p className="m-0 mt-1 text-base font-bold text-ink">{title}</p>
      {children && <p className="m-0 max-w-md text-sm text-muted">{children}</p>}
    </div>
  )
}

export function Loading({ label = 'Yükleniyor…' }: { label?: string }) {
  return (
    <p role="status" className="m-0 flex items-center justify-center gap-2 py-12 text-sm text-muted">
      <Loader2 size={18} className="animate-spin" aria-hidden="true" /> {label}
    </p>
  )
}

export function ErrorNote({ children }: { children: ReactNode }) {
  if (!children) return null
  return (
    <p role="alert" className="m-0 flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2 text-sm text-danger">
      <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" /> <span>{children}</span>
    </p>
  )
}

/** Seçenekler arasında geçiş (filtre): radyo grubu gibi davranır. */
export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { value: T; label: ReactNode }[]
  onChange: (v: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-1 rounded-xl bg-brand-soft/60 p-1 dark:bg-white/5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={`inline-flex h-9 items-center gap-1.5 rounded-lg px-3 text-sm font-medium transition ${
            value === o.value ? 'bg-surface text-ink shadow-sm' : 'text-muted hover:text-ink'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

// ------------------------------------------------------------ form alanları

const fieldBase =
  'w-full rounded-xl border border-line-strong bg-surface px-3.5 text-base text-ink placeholder:text-muted focus:border-brand focus:ring-3 focus:ring-brand/25 focus:outline-none'

export function Field({ label, hint, children, htmlFor }: { label: ReactNode; hint?: ReactNode; children: ReactNode; htmlFor: string }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={htmlFor} className="text-sm font-semibold text-ink">
        {label}
      </label>
      {children}
      {hint && <p className="m-0 text-[13px] text-muted">{hint}</p>}
    </div>
  )
}

export function TextInput(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={`${fieldBase} h-11 ${props.className ?? ''}`} />
}

export function TextArea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={`${fieldBase} resize-y py-2.5 leading-relaxed ${props.className ?? ''}`} />
}

export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={`${fieldBase} h-11 pr-8 ${props.className ?? ''}`} />
}

// -------------------------------------------------------------- bildirimler

type Toast = { id: number; tone: 'ok' | 'error' | 'info'; text: string }
type ToastCtx = { notify: (text: string, tone?: Toast['tone']) => void }
const ToastContext = createContext<ToastCtx>({ notify: () => {} })

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const next = useRef(1)
  const notify = useCallback((text: string, tone: Toast['tone'] = 'ok') => {
    const id = next.current++
    setToasts((t) => [...t, { id, tone, text }])
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === 'error' ? 8000 : 4500)
  }, [])
  return (
    <ToastContext.Provider value={{ notify }}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 z-[60] flex w-[min(420px,calc(100vw-2rem))] flex-col gap-2">
        {toasts.map((t) => (
          <div
            key={t.id}
            role={t.tone === 'error' ? 'alert' : 'status'}
            className="pointer-events-auto flex items-start gap-2.5 rounded-2xl border border-line bg-surface p-3.5 text-sm text-ink shadow-[0_12px_32px_rgba(15,27,61,0.18)]"
          >
            <span
              className={`mt-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-full ${
                t.tone === 'error' ? 'bg-danger/15 text-danger' : t.tone === 'info' ? 'bg-brand-soft text-brand' : 'bg-ok/15 text-ok'
              }`}
              aria-hidden="true"
            >
              {t.tone === 'error' ? <AlertTriangle size={14} /> : t.tone === 'info' ? <Info size={14} /> : <Check size={14} />}
            </span>
            <span className="flex-1 leading-relaxed">{t.text}</span>
            <button
              type="button"
              aria-label="Kapat"
              onClick={() => setToasts((all) => all.filter((x) => x.id !== t.id))}
              className="inline-flex size-6 items-center justify-center rounded-md text-muted hover:text-ink"
            >
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export const useToast = () => useContext(ToastContext)

// ---------------------------------------------------------- onay penceresi

type ConfirmOptions = { title: string; body?: ReactNode; confirmLabel: string; danger?: boolean }
type ConfirmCtx = (o: ConfirmOptions) => Promise<boolean>
const ConfirmContext = createContext<ConfirmCtx>(async () => false)

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<(ConfirmOptions & { resolve: (v: boolean) => void }) | null>(null)
  const confirm = useCallback<ConfirmCtx>((o) => new Promise((resolve) => setState({ ...o, resolve })), [])
  const close = (v: boolean) => {
    state?.resolve(v)
    setState(null)
  }
  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {state && <ConfirmDialog {...state} onClose={close} />}
    </ConfirmContext.Provider>
  )
}

export const useConfirm = () => useContext(ConfirmContext)

function ConfirmDialog({ title, body, confirmLabel, danger, onClose }: ConfirmOptions & { onClose: (v: boolean) => void }) {
  const id = useId()
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose(false)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      previous?.focus()
    }
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-4 sm:items-center" onClick={(e) => e.target === e.currentTarget && onClose(false)}>
      <div role="alertdialog" aria-modal="true" aria-labelledby={`${id}-t`} className="w-full max-w-md rounded-[20px] bg-surface p-6 shadow-2xl">
        <h2 id={`${id}-t`} className="m-0 text-lg font-bold text-ink">
          {title}
        </h2>
        {body && <div className="mt-2 text-[15px] leading-relaxed text-body">{body}</div>}
        <div className="mt-5 flex flex-wrap justify-end gap-2">
          <Button onClick={() => onClose(false)} autoFocus>
            Vazgeç
          </Button>
          <Button variant={danger ? 'danger' : 'primary'} onClick={() => onClose(true)}>
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  )
}
