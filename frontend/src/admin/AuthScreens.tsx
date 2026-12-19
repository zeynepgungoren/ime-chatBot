import { KeyRound, LogIn, Mail, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { LogoMark } from '../components/Art'
import { adminApi, AdminApiError, type AdminUser } from './api'
import { Button, ErrorNote, Field, TextInput } from './ui'

export type AuthView = { kind: 'login'; info?: string } | { kind: 'totp'; challenge: string } | { kind: 'forgot' } | { kind: 'set-password'; token: string }

export function AuthCard({ icon, title, intro, children }: { icon: ReactNode; title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center bg-bg bg-[radial-gradient(1200px_500px_at_85%_-10%,var(--brand-soft),transparent_60%)] px-4 py-10">
      <div className="w-full max-w-[440px]">
        <div className="mb-6 flex items-center justify-center gap-3">
          <LogoMark size={48} />
          <span className="flex flex-col">
            <span className="text-xl font-extrabold tracking-tight text-ink">İME Asistanı</span>
            <span className="text-sm text-muted">Yönetici paneli</span>
          </span>
        </div>
        <main className="rounded-[24px] border border-line bg-surface p-6 shadow-[0_12px_40px_rgba(15,27,61,0.08)] sm:p-8">
          <div className="mb-5 flex items-center gap-3">
            <span className="inline-flex size-11 items-center justify-center rounded-xl bg-brand-soft text-brand" aria-hidden="true">
              {icon}
            </span>
            <h1 className="m-0 text-xl font-bold text-ink">{title}</h1>
          </div>
          {intro && <p className="mt-0 mb-5 text-[15px] leading-relaxed text-muted">{intro}</p>}
          {children}
        </main>
      </div>
    </div>
  )
}

const errorText = (e: unknown) => (e instanceof AdminApiError ? e.message : 'Bir hata oluştu.')
export const linkBtn = 'text-sm font-medium text-brand underline underline-offset-2 hover:no-underline'

export function LoginScreen({ info, onDone, onTotp, onForgot }: {
  info?: string
  onDone: (u: AdminUser) => void
  onTotp: (challenge: string) => void
  onForgot: (email: string) => void
}) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const r = await adminApi.login(email.trim(), password)
      setPassword('')
      if ('totp_required' in r) onTotp(r.challenge)
      else onDone(r)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthCard icon={<LogIn size={22} />} title="Giriş yap">
      {info && (
        <p role="status" className="mt-0 mb-4 rounded-xl bg-ok/12 px-3 py-2 text-sm text-ok">
          {info}
        </p>
      )}
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label="E-posta" htmlFor="login-email">
          <TextInput id="login-email" type="email" autoComplete="username" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Şifre" htmlFor="login-password">
          <TextInput id="login-password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="primary" loading={busy} className="w-full">
          Giriş yap
        </Button>
        <button type="button" className={`${linkBtn} self-start`} onClick={() => onForgot(email)}>
          Şifremi unuttum
        </button>
      </form>
    </AuthCard>
  )
}

export function TotpScreen({ challenge, onDone, onBack }: { challenge: string; onDone: (u: AdminUser) => void; onBack: () => void }) {
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onDone(await adminApi.loginTotp(challenge, code.trim()))
    } catch (err) {
      setError(errorText(err))
      setCode('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthCard
      icon={<ShieldCheck size={22} />}
      title="Doğrulama kodu"
      intro={<>Telefonunuzdaki doğrulama uygulamasında (Google Authenticator, Microsoft Authenticator vb.) <strong className="text-ink">İME Asistanı</strong> için görünen 6 haneli kodu girin.</>}
    >
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label="Kod" htmlFor="totp-code">
          <TextInput
            id="totp-code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={20}
            required
            autoFocus
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="text-center font-mono text-xl tracking-[0.3em]"
          />
        </Field>
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="primary" loading={busy} className="w-full">
          Doğrula
        </Button>
        <p className="m-0 text-[13px] leading-relaxed text-muted">
          Telefonunuza erişemiyorsanız yedek kodlarınızdan birini girin (her biri bir kez kullanılır). Yedek kodlarınız da yoksa başka bir yöneticiden doğrulamanızı sıfırlamasını isteyin.
        </p>
        <button type="button" className={`${linkBtn} self-start`} onClick={onBack}>
          Girişe dön
        </button>
      </form>
    </AuthCard>
  )
}

export function ForgotScreen({ initialEmail, onBack }: { initialEmail: string; onBack: () => void }) {
  const [email, setEmail] = useState(initialEmail)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      setMessage((await adminApi.forgot(email.trim())).detail)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthCard icon={<Mail size={22} />} title="Şifremi unuttum" intro="Yönetici e-posta adresinizi girin; şifre sıfırlama bağlantısı gönderilecek (1 saat geçerli).">
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label="E-posta" htmlFor="forgot-email">
          <TextInput id="forgot-email" type="email" autoComplete="username" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        {message && (
          <p role="status" className="m-0 rounded-xl bg-ok/12 px-3 py-2 text-sm text-ok">
            {message}
          </p>
        )}
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="primary" loading={busy} className="w-full">
          Bağlantı gönder
        </Button>
        <button type="button" className={`${linkBtn} self-start`} onClick={onBack}>
          Girişe dön
        </button>
      </form>
    </AuthCard>
  )
}

export function SetPasswordScreen({ token, onDone, onBack }: { token: string; onDone: (info: string) => void; onBack: () => void }) {
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (password !== repeat) {
      setError('Şifreler aynı değil.')
      return
    }
    setBusy(true)
    setError('')
    try {
      onDone((await adminApi.setPassword(token, password)).detail)
    } catch (err) {
      setError(errorText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthCard icon={<KeyRound size={22} />} title="Şifre belirle" intro="En az 10 karakterlik, başka yerde kullanmadığınız bir şifre seçin. Uzun bir cümle de olabilir.">
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field label="Yeni şifre" htmlFor="new-password">
          <TextInput id="new-password" type="password" autoComplete="new-password" minLength={10} required autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
        </Field>
        <Field label="Yeni şifre (tekrar)" htmlFor="new-password2">
          <TextInput id="new-password2" type="password" autoComplete="new-password" minLength={10} required value={repeat} onChange={(e) => setRepeat(e.target.value)} />
        </Field>
        <ErrorNote>{error}</ErrorNote>
        <Button type="submit" variant="primary" loading={busy} className="w-full">
          Şifreyi kaydet
        </Button>
        <button type="button" className={`${linkBtn} self-start`} onClick={onBack}>
          Girişe dön
        </button>
      </form>
    </AuthCard>
  )
}
