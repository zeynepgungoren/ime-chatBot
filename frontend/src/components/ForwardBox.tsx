import { Check, Send } from 'lucide-react'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, type ForwardOffer } from '../utils/api'

type State = 'ask' | 'email' | 'sending' | 'done' | 'cancelled'

/** Botun cevaplayamadığı soruda: "danışmana iletilsin mi?". Evet denirse önce
 *  (isteğe bağlı) e-posta sorulur; soru ancak bu adımda gönder denince iletilir.
 *  Yeni soru sorulunca (active=false) yarım kalan kutu kapanır. */
export function ForwardBox({ offer, active }: { offer: ForwardOffer; active: boolean }) {
  const [state, setState] = useState<State>('ask')
  const [email, setEmail] = useState('')
  const [error, setError] = useState('')
  const [done, setDone] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const id = useId()

  useEffect(() => {
    if (state === 'email') inputRef.current?.focus()
  }, [state])

  async function send(withEmail: string | null) {
    setState('sending')
    setError('')
    try {
      const res = await api.forward(offer, withEmail)
      setDone(res.detail)
      setState('done')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Soru iletilemedi. Lütfen tekrar deneyin.')
      setState('email')
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    const value = email.trim()
    if (!value) {
      setError('E-posta adresi yazın ya da "E-posta vermeden ilet"i seçin.')
      inputRef.current?.focus()
      return
    }
    if (!inputRef.current?.checkValidity()) {
      setError('Lütfen geçerli bir e-posta adresi girin.')
      inputRef.current?.focus()
      return
    }
    send(value)
  }

  // Yeni soru sorulduysa karar verilmemiş kutu kapanır (eski soru yanlışlıkla iletilmesin)
  const expired = !active && (state === 'ask' || state === 'email')
  if (state === 'cancelled' || expired) return <p className="m-0 text-sm text-muted">Soru iletilmedi.</p>
  if (state === 'done')
    return (
      <p role="status" className="m-0 flex items-start gap-2 rounded-xl bg-green-50 px-3.5 py-2.5 text-sm text-green-900 dark:bg-green-950/40 dark:text-green-200">
        <Check size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
        {done}
      </p>
    )

  const box = 'flex max-w-xl flex-col gap-3 rounded-2xl border border-amber-300/70 bg-warn-bg px-4 py-4 text-warn-ink sm:px-5'
  const primary = 'inline-flex h-11 items-center gap-2 rounded-xl bg-ink px-4 text-sm font-semibold text-surface disabled:opacity-60'
  const outline = 'inline-flex h-11 items-center rounded-xl border border-amber-400/70 px-4 text-sm font-medium text-ink disabled:opacity-60'

  if (state === 'ask')
    return (
      <div className={box}>
        <p className="m-0 font-semibold text-ink">Bu soruyu İME danışmanına iletmemizi ister misin?</p>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={primary} onClick={() => setState('email')}>
            <Send size={16} aria-hidden="true" />
            Evet, ilet
          </button>
          <button type="button" className={outline} onClick={() => setState('cancelled')}>
            Hayır
          </button>
        </div>
      </div>
    )

  const sending = state === 'sending'
  return (
    <form className={box} onSubmit={onSubmit} noValidate>
      <label htmlFor={id} className="font-semibold text-ink">
        Cevap gelince e-postayla haber almak ister misin? <span className="font-normal text-muted">(isteğe bağlı)</span>
      </label>
      <input
        ref={inputRef}
        id={id}
        type="email"
        maxLength={254}
        autoComplete="email"
        placeholder="ornek@gmail.com"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        disabled={sending}
        className="h-12 rounded-xl border border-amber-400/70 bg-surface px-3.5 text-base text-ink"
      />
      <p className="m-0 text-[13px]">E-posta adresin yalnızca bu sorunun cevabını sana iletmek için kullanılır ve cevap gönderildikten sonra silinir.</p>
      <div className="flex flex-wrap gap-2">
        <button type="submit" className={primary} disabled={sending}>
          <Send size={16} aria-hidden="true" />
          {sending ? 'İletiliyor…' : 'Soruyu ilet'}
        </button>
        <button type="button" className={outline} disabled={sending} onClick={() => send(null)}>
          E-posta vermeden ilet
        </button>
        <button type="button" className="h-11 px-3 text-sm text-muted underline disabled:opacity-60" disabled={sending} onClick={() => setState('cancelled')}>
          Vazgeç
        </button>
      </div>
      {error && (
        <p role="alert" className="m-0 text-sm font-medium text-danger">
          {error}
        </p>
      )}
    </form>
  )
}
