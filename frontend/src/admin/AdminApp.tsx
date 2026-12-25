import { Inbox, LayoutDashboard, LogOut, MessageSquareText, MessagesSquare, MoonStar, ShieldCheck, Users } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { LogoMark } from '../components/Art'
import { ThemeToggle } from '../components/ThemeToggle'
import { adminApi, setUnauthorizedHandler, type AdminUser } from './api'
import { AuthCard, ForgotScreen, linkBtn, LoginScreen, SetPasswordScreen, TotpScreen, type AuthView } from './AuthScreens'
import { FeedbackPage } from './pages/Feedback'
import { ForwardedPage } from './pages/Forwarded'
import { NightlyPage } from './pages/Nightly'
import { OverviewPage } from './pages/Overview'
import { QuestionsPage } from './pages/Questions'
import { TotpSettings, UsersPage } from './pages/Users'
import { ConfirmProvider, CountBadge, Loading, ToastProvider } from './ui'

export type PageKey = 'summary' | 'questions' | 'forwarded' | 'feedback' | 'nightly' | 'users'

const PAGES: { key: PageKey; label: string; Icon: typeof Inbox }[] = [
  { key: 'summary', label: 'Özet', Icon: LayoutDashboard },
  { key: 'forwarded', label: 'Cevap bekleyenler', Icon: Inbox },
  { key: 'feedback', label: 'Geri bildirimler', Icon: MessageSquareText },
  { key: 'questions', label: 'Soru-cevap kayıtları', Icon: MessagesSquare },
  { key: 'nightly', label: 'Gece görevi', Icon: MoonStar },
  { key: 'users', label: 'Yöneticiler ve hesabım', Icon: Users },
]

// ---------------------------------------------------------- ortak bağlam

type Counts = { forwarded: number; feedback: number }
type AdminCtx = {
  user: AdminUser
  setUser: (u: AdminUser) => void
  counts: Counts
  refreshCounts: () => void
  /** faqFilter: Soru-cevap kayıtları bu SSS filtresiyle açılır (ör. 'awaiting') */
  go: (page: PageKey, faqFilter?: string) => void
  faqFilter?: string
}
const AdminContext = createContext<AdminCtx | null>(null)
export function useAdmin(): AdminCtx {
  const ctx = useContext(AdminContext)
  if (!ctx) throw new Error('useAdmin, AdminApp içinde kullanılmalı')
  return ctx
}

const BADGE_REFRESH_MS = 60_000

function pageFromHash(): PageKey {
  const key = location.hash.slice(1)
  return (PAGES.some((p) => p.key === key) ? key : 'summary') as PageKey
}

// ------------------------------------------------------------- uygulama

export default function AdminApp() {
  const [user, setUser] = useState<AdminUser | null>(null)
  const [auth, setAuth] = useState<AuthView | null>(null) // null: oturum kontrol ediliyor
  const [forgotEmail, setForgotEmail] = useState('')

  const toLogin = useCallback((info?: string) => {
    setUser(null)
    setAuth({ kind: 'login', info })
  }, [])

  useEffect(() => {
    setUnauthorizedHandler(() => toLogin())
    // Davet/sıfırlama bağlantısı: /admin#sifre=<değer> (# kısmı sunucuya gitmez)
    const match = location.hash.match(/^#sifre=([\w-]+)$/)
    if (match) {
      history.replaceState(null, '', location.pathname) // değer adres çubuğunda kalmasın
      setAuth({ kind: 'set-password', token: match[1] })
      return
    }
    adminApi.me().then(
      (u) => setUser(u),
      () => setAuth({ kind: 'login' }),
    )
  }, [toLogin])

  if (user) {
    return (
      <ToastProvider>
        <ConfirmProvider>
          {user.must_set_up_2fa ? (
            <TotpSetupScreen initialUser={user} onDone={setUser} onLogout={() => toLogin()} />
          ) : (
            <Shell user={user} setUser={setUser} onLogout={() => toLogin()} />
          )}
        </ConfirmProvider>
      </ToastProvider>
    )
  }
  if (!auth) return <Loading label="Oturum kontrol ediliyor…" />
  const enter = (u: AdminUser) => {
    setAuth(null)
    setUser(u)
  }
  switch (auth.kind) {
    case 'totp':
      return <TotpScreen challenge={auth.challenge} onDone={enter} onBack={() => toLogin()} />
    case 'forgot':
      return <ForgotScreen initialEmail={forgotEmail} onBack={() => toLogin()} />
    case 'set-password':
      return <SetPasswordScreen token={auth.token} onDone={(info) => toLogin(info)} onBack={() => toLogin()} />
    default:
      return (
        <LoginScreen
          info={auth.info}
          onDone={enter}
          onTotp={(challenge) => setAuth({ kind: 'totp', challenge })}
          onForgot={(email) => {
            setForgotEmail(email)
            setAuth({ kind: 'forgot' })
          }}
        />
      )
  }
}

async function endSession() {
  try {
    await adminApi.logout()
  } catch {
    /* oturum zaten bitmiş olabilir */
  }
}

/** İki adımlı giriş zorunlu: kurulmadan panel açılmaz. Yeni kullanıcı bilgisi, yedek
 *  kodlar kaydedilene kadar burada bekletilir; yoksa panel açılır ve kodlar kaybolurdu. */
function TotpSetupScreen({ initialUser, onDone, onLogout }: { initialUser: AdminUser; onDone: (u: AdminUser) => void; onLogout: () => void }) {
  const [user, setUser] = useState(initialUser)
  return (
    <AuthCard
      icon={<ShieldCheck size={22} />}
      title="İki adımlı girişi kurun"
      intro="Paneli kullanmak için telefonunuza bir doğrulama uygulaması bağlamanız gerekiyor. Sonraki girişlerinizde şifreden sonra uygulamadaki 6 haneli kod istenir."
    >
      <TotpSettings user={user} setUser={setUser} required onCodesSaved={() => onDone(user)} />
      <button type="button" className={`${linkBtn} mt-5 block`} onClick={() => endSession().then(onLogout)}>
        Çıkış yap
      </button>
    </AuthCard>
  )
}

// ---------------------------------------------------------- yerleşim

function Shell({ user, setUser, onLogout }: { user: AdminUser; setUser: (u: AdminUser) => void; onLogout: () => void }) {
  const [page, setPage] = useState<PageKey>(pageFromHash)
  const [faqFilter, setFaqFilter] = useState<string>()
  const [counts, setCounts] = useState<Counts>({ forwarded: 0, feedback: 0 })

  const refreshCounts = useCallback(() => {
    adminApi.summary(1).then(
      (s) => setCounts({ forwarded: s.forwarded_pending, feedback: s.feedback_unread }),
      () => {},
    )
  }, [])

  // Yeni bildirimler sayfa yenilenmeden de düşsün
  useEffect(() => {
    refreshCounts()
    const id = window.setInterval(() => !document.hidden && refreshCounts(), BADGE_REFRESH_MS)
    document.addEventListener('visibilitychange', refreshCounts)
    return () => {
      window.clearInterval(id)
      document.removeEventListener('visibilitychange', refreshCounts)
    }
  }, [refreshCounts])

  useEffect(() => {
    const total = counts.forwarded + counts.feedback
    document.title = `${total ? `(${total}) ` : ''}Yönetici · İME Asistanı · Balıkesir Üniversitesi`
  }, [counts])

  useEffect(() => {
    const onHash = () => setPage(pageFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  const go = useCallback((p: PageKey, filter?: string) => {
    setFaqFilter(filter)
    history.replaceState(null, '', `#${p}`)
    setPage(p)
    document.getElementById('admin-main')?.scrollTo({ top: 0 })
  }, [])

  async function logout() {
    await endSession()
    onLogout()
  }

  const badge = (k: PageKey) => (k === 'forwarded' ? counts.forwarded : k === 'feedback' ? counts.feedback : 0)

  return (
    <AdminContext.Provider value={{ user, setUser, counts, refreshCounts, go, faqFilter }}>
      <div className="flex h-dvh flex-col overflow-hidden bg-bg bg-[radial-gradient(1200px_500px_at_85%_-10%,var(--brand-soft),transparent_60%)] font-sans text-ink">
        <a href="#admin-main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-xl focus:bg-brand focus:px-4 focus:py-3 focus:text-brand-ink">
          İçeriğe geç
        </a>
        <TopBar user={user} onLogout={logout} />

        {/* Dar ekran: yatay kayan menü */}
        <nav aria-label="Bölümler" className="mx-auto w-full max-w-[1500px] shrink-0 px-3 pt-2 sm:px-6 lg:hidden">
          <ul className="m-0 flex list-none gap-1 overflow-x-auto rounded-2xl border border-line bg-surface/75 p-1.5 backdrop-blur-xl [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {PAGES.map(({ key, label, Icon }) => (
              <li key={key}>
                <NavButton active={page === key} onClick={() => go(key)} compact>
                  <Icon size={17} aria-hidden="true" />
                  <span className="whitespace-nowrap">{label}</span>
                  <CountBadge count={badge(key)} />
                </NavButton>
              </li>
            ))}
          </ul>
        </nav>

        <div className="mx-auto flex min-h-0 w-full max-w-[1500px] flex-1 gap-6 px-3 sm:px-6">
          <nav aria-label="Bölümler" className="hidden w-64 shrink-0 py-6 lg:block">
            <ul className="m-0 flex list-none flex-col gap-1 p-0">
              {PAGES.map(({ key, label, Icon }) => (
                <li key={key}>
                  <NavButton active={page === key} onClick={() => go(key)}>
                    <Icon size={19} aria-hidden="true" />
                    <span>{label}</span>
                    <CountBadge count={badge(key)} />
                  </NavButton>
                </li>
              ))}
            </ul>
          </nav>
          <main id="admin-main" tabIndex={-1} className="min-w-0 flex-1 overflow-y-auto py-6 focus:outline-none">
            <div className="pb-16">
              {page === 'summary' && <OverviewPage />}
              {page === 'questions' && <QuestionsPage />}
              {page === 'forwarded' && <ForwardedPage />}
              {page === 'feedback' && <FeedbackPage />}
              {page === 'nightly' && <NightlyPage />}
              {page === 'users' && <UsersPage />}
            </div>
          </main>
        </div>
      </div>
    </AdminContext.Provider>
  )
}

function NavButton({ active, onClick, compact, children }: { active: boolean; onClick: () => void; compact?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      className={`flex w-full items-center gap-2.5 rounded-xl font-medium transition ${compact ? 'h-10 px-3 text-sm' : 'h-12 px-3.5 text-[15px]'} ${
        active ? 'bg-brand text-brand-ink shadow-[0_6px_16px_rgba(47,91,234,0.25)]' : 'text-body hover:bg-surface hover:text-ink'
      }`}
    >
      {children}
    </button>
  )
}

function TopBar({ user, onLogout }: { user: AdminUser; onLogout: () => void }) {
  // Öğrenci sayfasındaki başlıkla aynı tasarım: cam görünümlü, yüzen çubuk
  return (
    <header className="mx-auto w-full max-w-[1500px] shrink-0 px-3 pt-3 sm:px-6 sm:pt-4">
      <div className="flex items-center justify-between gap-3 rounded-2xl border border-line bg-surface/75 py-2 pr-2 pl-2.5 shadow-[0_4px_24px_rgba(15,27,61,0.06)] backdrop-blur-xl sm:pr-2.5 sm:pl-3">
        <a href="/admin" className="flex min-w-0 items-center gap-3 text-ink no-underline">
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
        </a>

        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
          <ThemeToggle />
          <span className="mx-0.5 hidden h-6 w-px bg-line sm:block" aria-hidden="true" />
          <span className="hidden items-center gap-2.5 sm:flex" title={user.email}>
            <span className="inline-flex size-9 items-center justify-center rounded-full bg-gradient-to-br from-brand to-violet text-sm font-bold text-brand-ink" aria-hidden="true">
              {initials(user.name)}
            </span>
            <span className="hidden flex-col leading-tight lg:flex">
              <span className="text-sm font-semibold text-ink">{user.name}</span>
              <span className="text-xs text-muted">{user.email}</span>
            </span>
            <span className="sr-only lg:hidden">{user.name}</span>
          </span>
          <button
            type="button"
            onClick={onLogout}
            className="inline-flex h-10 items-center gap-2 rounded-xl px-2.5 text-[15px] font-medium text-body transition-colors hover:bg-brand-soft hover:text-ink sm:px-3 dark:hover:bg-white/5"
          >
            <LogOut size={18} aria-hidden="true" />
            <span>Çıkış</span>
          </button>
        </div>
      </div>
    </header>
  )
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toLocaleUpperCase('tr-TR'))
    .join('')
}
