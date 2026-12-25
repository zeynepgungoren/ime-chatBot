import { KeyRound, LogIn, Mail, MessageSquare, ShieldCheck } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { LogoMark } from '../components/Art'
import { ThemeToggle } from '../components/ThemeToggle'
import { adminApi, AdminApiError, type AdminUser } from './api'
import { Button, ErrorNote, Field, TextInput } from './ui'

export type AuthView = { kind: 'login'; info?: string } | { kind: 'totp'; challenge: string } | { kind: 'forgot' } | { kind: 'set-password'; token: string }

export function AuthCard({ icon, title, intro, children }: { icon: ReactNode; title: string; intro?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-full flex-col bg-bg bg-[radial-gradient(1200px_500px_at_85%_-10%,var(--brand-soft),transparent_60%)]">
      {/* Panel ve öğrenci sayfasıyla aynı cam görünümlü başlık */}
      <header className="mx-auto w-full max-w-[1500px] shrink-0 px-3 pt-3 sm:px-6 sm:pt-4">
        <div className="flex items-center justify-between gap-3 rounded-2xl border border-line bg-surface/75 py-2 pr-2 pl-2.5 shadow-[0_4px_24px_rgba(15,27,61,0.06)] backdrop-blur-xl sm:pr-2.5 sm:pl-3">
          <span className="flex min-w-0 items-center gap-3 text-ink">
            <LogoMark size={40} />
            <span className="flex min-w-0 flex-col gap-0.5">
              <span className="truncate text-[10px] font-semibold uppercase leading-none tracking-wide text-brand sm:text-[11px] sm:tracking-wider">Balıkesir Üniversitesi</span>
              <span className="truncate text-lg leading-tight font-extrabold tracking-tight">İME Asistanı</span>
            </span>
            <span className="hidden h-8 w-px shrink-0 bg-line md:block" aria-hidden="true" />
            <span className="hidden items-center gap-1.5 rounded-full bg-brand-soft px-2.5 py-1 text-[13px] font-semibold text-brand md:inline-flex dark:bg-white/5">
              <ShieldCheck size={15} aria-hidden="true" />
              Yönetici paneli
            </span>
          </span>
          <span className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <ThemeToggle />
            <span className="mx-0.5 hidden h-6 w-px bg-line sm:block" aria-hidden="true" />
            <a
              href="/"
              className="inline-flex h-10 items-center gap-2 rounded-xl px-2.5 text-[15px] font-medium text-body no-underline transition-colors hover:bg-brand-soft hover:text-ink sm:px-3 dark:hover:bg-white/5"
            >
              <MessageSquare size={18} aria-hidden="true" />
              <span className="hidden sm:inline">Öğrenci sayfası</span>
              <span className="sr-only sm:hidden">Öğrenci sayfası</span>
            </a>
          </span>
        </div>
      </header>

      <div className="flex flex-1 items-center justify-center px-4 py-10">
        <main className="w-full max-w-[440px] rounded-[24px] border border-line bg-surface/85 p-6 shadow-[0_12px_40px_rgba(15,27,61,0.08)] backdrop-blur-xl sm:p-8">
          <div className="mb-5 flex items-center gap-3">
            <span className="inline-flex size-11 items-center justify-center rounded-xl bg-gradient-to-br from-brand to-violet text-brand-ink shadow-[0_6px_16px_rgba(47,91,234,0.25)]" aria-hidden="true">
              {icon}
            </span>
            <span className="flex flex-col gap-0.5">
              <span className="text-[11px] font-semibold uppercase leading-none tracking-wider text-muted">Yönetici paneli</span>
              <h1 className="m-0 text-xl font-bold text-ink">{title}</h1>
            </span>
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
