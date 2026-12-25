import { ChevronDown, Copy, History, KeyRound, Link2, ShieldCheck, ShieldOff, Smartphone, Trash2, UserPlus } from 'lucide-react'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { useAdmin } from '../AdminApp'
import { adminApi, AdminApiError, fmtDate, type AdminUser, type AuditEntry, type LinkResult } from '../api'
import { Button, Card, ErrorNote, Field, Loading, PageHeader, Tag, TextInput, useConfirm, useToast } from '../ui'

const errText = (e: unknown) => (e instanceof AdminApiError ? e.message : 'Bir hata oluştu.')

export function UsersPage() {
  return (
    <>
      <PageHeader title="Yöneticiler ve hesabım" description="Panele girebilecek kişileri yönetin; kendi şifrenizi ve iki adımlı girişinizi ayarlayın." />
      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] xl:items-start">
        <div className="flex flex-col gap-5">
          <UsersCard />
          <AuditCard />
        </div>
        <div className="flex flex-col gap-5">
          <TotpCard />
          <PasswordCard />
        </div>
      </div>
    </>
  )
}

// ------------------------------------------------------------ yöneticiler

function UsersCard() {
  const { user: me } = useAdmin()
  const { notify } = useToast()
  const [users, setUsers] = useState<AdminUser[] | null>(null)
  const [error, setError] = useState('')
  const [links, setLinks] = useState<Record<number, LinkResult>>({})
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [adding, setAdding] = useState(false)
  const [addError, setAddError] = useState('')

  const load = useCallback(() => {
    adminApi.users().then(setUsers, (e) => setError(errText(e)))
  }, [])
  useEffect(load, [load])

  async function add(e: FormEvent) {
    e.preventDefault()
    setAddError('')
    setAdding(true)
    try {
      const r = await adminApi.addUser(name.trim(), email.trim())
      setName('')
      setEmail('')
      setLinks((l) => ({ ...l, [r.user.id]: r }))
      notify(`${r.user.name} eklendi.`)
      load()
    } catch (err) {
      setAddError(errText(err))
    } finally {
      setAdding(false)
    }
  }

  return (
    <Card>
      <h2 className="mt-0 mb-1 text-lg font-bold text-ink">Yöneticiler</h2>
      <p className="mt-0 mb-4 text-sm text-muted">Eklediğiniz kişiye şifresini belirleyeceği tek kullanımlık bir bağlantı e-postayla gönderilir (72 saat geçerli).</p>

      {error && <ErrorNote>{error}</ErrorNote>}
      {!users ? (
        <Loading />
      ) : (
        <ul className="m-0 flex list-none flex-col gap-3 p-0">
          {users.map((u) => (
            <li key={u.id}>
              <UserRow
                u={u}
                isMe={u.id === me.id}
                link={links[u.id]}
                onLink={(r) => setLinks((l) => ({ ...l, [u.id]: r }))}
                onChanged={load}
              />
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={add} className="mt-5 flex flex-col gap-3 border-t border-line pt-5">
        <h3 className="m-0 flex items-center gap-2 text-base font-bold text-ink">
          <UserPlus size={18} className="text-brand" aria-hidden="true" /> Yönetici ekle
        </h3>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Ad soyad" htmlFor="new-user-name">
            <TextInput id="new-user-name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />
          </Field>
          <Field label="E-posta" htmlFor="new-user-email">
            <TextInput id="new-user-email" type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="off" />
          </Field>
        </div>
        <ErrorNote>{addError}</ErrorNote>
        <div>
          <Button type="submit" variant="primary" loading={adding} icon={<UserPlus size={17} aria-hidden="true" />}>
            Ekle ve davet gönder
          </Button>
        </div>
      </form>
    </Card>
  )
}

function UserRow({ u, isMe, link, onLink, onChanged }: {
  u: AdminUser
  isMe: boolean
  link?: LinkResult
  onLink: (r: LinkResult) => void
  onChanged: () => void
}) {
  const confirm = useConfirm()
  const { notify } = useToast()
  const [busy, setBusy] = useState(false)

  async function act(kind: 'link' | 'activate' | 'deactivate' | 'reset2fa' | 'delete') {
    const questions = {
      delete: { title: 'Yönetici hesabı silinsin mi?', body: `${u.name} (${u.email}) kalıcı olarak silinir.`, confirmLabel: 'Sil', danger: true },
      deactivate: { title: 'Hesap pasif yapılsın mı?', body: 'Kişi artık giriş yapamaz ve açık oturumu kapanır.', confirmLabel: 'Pasif yap', danger: true },
      reset2fa: {
        title: 'Doğrulama uygulaması kapatılsın mı?',
        body: 'Yalnızca kişi telefonunu kaybettiyse yapın; şifresiyle girip uygulamayı yeniden kurmalıdır.',
        confirmLabel: 'Doğrulamayı sıfırla',
        danger: true,
      },
    } as const
    if (kind in questions && !(await confirm(questions[kind as keyof typeof questions]))) return
    setBusy(true)
    try {
      if (kind === 'link') {
        const r = await adminApi.sendLink(u.id)
        onLink(r)
        if (r.emailed) notify(`Bağlantı ${u.email} adresine gönderildi.`)
      } else {
        if (kind === 'reset2fa') await adminApi.resetUser2fa(u.id)
        else if (kind === 'delete') await adminApi.deleteUser(u.id)
        else await adminApi.setUserActive(u.id, kind === 'activate')
        notify(
          kind === 'reset2fa' ? 'Doğrulama uygulaması kapatıldı.' : kind === 'delete' ? 'Hesap silindi.' : kind === 'activate' ? 'Hesap etkinleştirildi.' : 'Hesap pasif yapıldı.',
        )
        onChanged()
      }
    } catch (e) {
      notify(errText(e), 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={`rounded-2xl border p-4 ${u.is_active ? 'border-line' : 'border-dashed border-line-strong opacity-75'}`}>
      <div className="flex flex-wrap items-start gap-3">
        <span className="inline-flex size-10 shrink-0 items-center justify-center rounded-full bg-brand-soft text-sm font-bold text-brand" aria-hidden="true">
          {u.name.trim()[0]?.toLocaleUpperCase('tr-TR')}
        </span>
        <div className="min-w-0 flex-1">
          <p className="m-0 font-bold text-ink">
            {u.name}
            {isMe && <span className="font-normal text-muted"> (siz)</span>}
          </p>
          <p className="m-0 text-sm break-all text-muted">{u.email}</p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[13px] text-muted">
            {!u.is_active ? <Tag tone="danger">Pasif</Tag> : !u.has_password ? <Tag tone="warn">Davet edildi, şifre belirlemedi</Tag> : <Tag tone="ok">Etkin</Tag>}
            {u.totp_enabled ? (
              <Tag tone="ok" icon={<ShieldCheck size={12} aria-hidden="true" />}>
                Doğrulama uygulaması açık
              </Tag>
            ) : (
              u.has_password && <Tag>İki adımlı giriş kapalı</Tag>
            )}
            <span>· son giriş: {u.last_login_at ? fmtDate(u.last_login_at) : 'hiç'}</span>
          </div>
        </div>
      </div>

      {link && (
        <div className="mt-3 rounded-xl bg-brand-soft/60 p-3 text-sm dark:bg-white/[0.03]">
          {link.emailed ? (
            <p className="m-0 text-body">Bağlantı {link.user.email} adresine e-postayla gönderildi.</p>
          ) : (
            <>
              <p className="m-0 mb-1.5 text-body">E-posta gönderilemedi. Bu bağlantıyı kişiye kendiniz iletin (tek kullanımlık):</p>
              <div className="flex flex-wrap items-center gap-2">
                <code className="min-w-0 flex-1 rounded-lg bg-surface px-2 py-1.5 text-xs break-all text-ink">{link.link}</code>
                <CopyButton text={link.link ?? ''} label="Bağlantıyı kopyala" />
              </div>
            </>
          )}
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        {u.is_active && (
          <Button size="sm" icon={<Link2 size={15} aria-hidden="true" />} onClick={() => act('link')} disabled={busy}>
            {u.has_password ? 'Şifre sıfırlama bağlantısı' : 'Daveti yeniden gönder'}
          </Button>
        )}
        {!isMe && u.totp_enabled && (
          <Button size="sm" icon={<ShieldOff size={15} aria-hidden="true" />} onClick={() => act('reset2fa')} disabled={busy}>
            Doğrulamayı sıfırla
          </Button>
        )}
        {!isMe && (
          <>
            <Button size="sm" onClick={() => act(u.is_active ? 'deactivate' : 'activate')} disabled={busy}>
              {u.is_active ? 'Pasif yap' : 'Etkinleştir'}
            </Button>
            <Button size="sm" variant="danger-outline" icon={<Trash2 size={15} aria-hidden="true" />} onClick={() => act('delete')} disabled={busy} className="sm:ml-auto">
              Sil
            </Button>
          </>
        )}
      </div>
    </div>
  )
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const { notify } = useToast()
  return (
    <Button
      size="sm"
      icon={<Copy size={15} aria-hidden="true" />}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
          notify('Kopyalandı.')
        } catch {
          notify('Kopyalanamadı; elle seçip kopyalayın.', 'error')
        }
      }}
    >
      {label}
    </Button>
  )
}

// ------------------------------------------------- doğrulama uygulaması

function TotpCard() {
  const { user, setUser } = useAdmin()
  return (
    <Card>
      <h2 className="mt-0 mb-1 flex items-center gap-2 text-lg font-bold text-ink">
        <Smartphone size={19} className="text-brand" aria-hidden="true" /> İki adımlı giriş
      </h2>
      <p className="mt-0 mb-4 text-sm text-muted">Girişte şifreden sonra telefonunuzdaki doğrulama uygulamasının ürettiği 6 haneli kod istenir.</p>
      <TotpSettings user={user} setUser={setUser} />
    </Card>
  )
}

/** required: zorunlu ilk kurulum ekranı (kapatma seçeneği ve öneri notu gösterilmez). */
export function TotpSettings({ user, setUser, required = false, onCodesSaved }: {
  user: AdminUser
  setUser: (u: AdminUser) => void
  required?: boolean
  onCodesSaved?: () => void
}) {
  const { notify } = useToast()
  const [setup, setSetup] = useState<{ secret: string; qr_svg: string } | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function begin() {
    setError('')
    setBusy(true)
    try {
      setSetup(await adminApi.totpSetup())
      setCode('')
    } catch (e) {
      setError(errText(e))
    } finally {
      setBusy(false)
    }
  }

  async function enable(e: FormEvent) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const r = await adminApi.totpEnable(code.trim())
      setUser(r.user)
      setCodes(r.recovery_codes)
      setSetup(null)
      setCode('')
      notify('Doğrulama uygulaması açıldı.')
    } catch (err) {
      setError(errText(err))
    } finally {
      setBusy(false)
    }
  }

  async function disable(e: FormEvent) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      setUser(await adminApi.totpDisable(password, code.trim()))
      setPassword('')
      setCode('')
      setCodes(null)
      notify('Doğrulama uygulaması kapatıldı.')
    } catch (err) {
      setError(errText(err))
    } finally {
      setBusy(false)
    }
  }

  const left = user.recovery_codes_left ?? 0

  return (
    <>
      {codes && (
        <div className="mb-4 rounded-2xl border border-warn-ink/30 bg-warn-bg p-4 text-sm text-warn-ink">
          <p className="m-0 mb-2">
            <strong>Yedek kodlarınız (yalnızca şimdi gösterilir).</strong> Telefonunuzu kaybederseniz bunlarla girebilirsiniz; her biri bir kez kullanılır.
            Yazdırın ya da güvenli bir yerde saklayın.
          </p>
          <ul className="m-0 mb-3 grid list-none grid-cols-2 gap-1.5 p-0 font-mono text-[15px]">
            {codes.map((c) => (
              <li key={c} className="rounded-lg bg-surface px-2 py-1 text-center text-ink">
                {c}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2">
            <CopyButton text={codes.join('\n')} label="Kodları kopyala" />
            <Button
              size="sm"
              variant={required ? 'primary' : 'ghost'}
              onClick={() => {
                setCodes(null)
                onCodesSaved?.()
              }}
            >
              {required ? 'Kaydettim, panele geç' : 'Kaydettim, gizle'}
            </Button>
          </div>
        </div>
      )}

      {required && user.totp_enabled ? null : user.totp_enabled ? (
        <>
          <p className="m-0 flex flex-wrap items-center gap-2 text-[15px] text-body">
            <Tag tone="ok" icon={<ShieldCheck size={12} aria-hidden="true" />}>
              Açık
            </Tag>
            Kalan yedek kod: <strong className="text-ink">{left}</strong>
          </p>
          {left <= 2 && <p className="mt-2 mb-0 text-sm text-warn-ink">Yedek kodlarınız azaldı: kapatıp yeniden kurarak yeni kodlar alın.</p>}
          <details className="mt-4">
            <summary className="cursor-pointer text-sm font-semibold text-danger">Doğrulama uygulamasını kapat / yeniden kur</summary>
            <form onSubmit={disable} className="mt-3 flex flex-col gap-3">
              <Field label="Şifreniz" htmlFor="td-pass">
                <TextInput id="td-pass" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
              </Field>
              <Field label="Uygulamadaki kod (ya da yedek kod)" htmlFor="td-code">
                <TextInput id="td-code" inputMode="numeric" autoComplete="one-time-code" maxLength={20} required value={code} onChange={(e) => setCode(e.target.value)} />
              </Field>
              <ErrorNote>{error}</ErrorNote>
              <div>
                <Button type="submit" variant="danger-outline" loading={busy}>
                  Kapat
                </Button>
              </div>
            </form>
          </details>
        </>
      ) : setup ? (
        <form onSubmit={enable} className="flex flex-col gap-3">
          <p className="m-0 text-sm text-body">
            <strong>1.</strong> Telefonunuzdaki Google Authenticator veya Microsoft Authenticator uygulamasını açın, <em>hesap ekle → QR kodu tara</em>'yı seçip bu kodu
            okutun (telefonun kamerasıyla değil, uygulamanın içinden):
          </p>
          {/* QR kod sunucuda üretilen SVG; kullanıcı girdisi içermez */}
          <div
            className="self-center rounded-2xl bg-white p-3 [&_svg]:block [&_svg]:h-auto [&_svg]:w-48"
            role="img"
            aria-label="Doğrulama uygulaması için QR kod"
            dangerouslySetInnerHTML={{ __html: setup.qr_svg }}
          />
          <p className="m-0 text-[13px] text-muted">
            Okutamıyorsanız anahtarı elle girin (zaman tabanlı):
            <code className="mt-1 block rounded-lg bg-bg px-2 py-1.5 text-sm tracking-wider break-words text-ink dark:bg-white/5">{setup.secret}</code>
          </p>
          <Field label={<><strong>2.</strong> Uygulamada görünen 6 haneli kod</>} htmlFor="te-code">
            <TextInput
              id="te-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={10}
              required
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className="max-w-48 text-center font-mono text-lg tracking-[0.3em]"
            />
          </Field>
          <ErrorNote>{error}</ErrorNote>
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" loading={busy}>
              Doğrula ve aç
            </Button>
            <Button onClick={() => setSetup(null)} disabled={busy}>
              Vazgeç
            </Button>
          </div>
        </form>
      ) : (
        <>
          {!required && (
            <p className="m-0 mb-3 rounded-xl bg-warn-bg p-3 text-sm text-warn-ink">
              Kapalı. Şifreniz ele geçirilse bile hesabınıza girilememesi için açmanız önerilir.
            </p>
          )}
          <ErrorNote>{error}</ErrorNote>
          <Button variant="primary" onClick={begin} loading={busy} icon={<ShieldCheck size={17} aria-hidden="true" />}>
            Kurulumu başlat
          </Button>
        </>
      )}
    </>
  )
}

// ------------------------------------------------------- işlem geçmişi

const AUDIT_PAGE = 10

function AuditCard() {
  const [items, setItems] = useState<AuditEntry[] | null>(null)
  const [total, setTotal] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  // Hep baştan çekilir: arada yeni kayıt düşerse sayfalar kayıp aynı satır iki kez gelmesin
  const load = useCallback(async (count: number) => {
    setBusy(true)
    try {
      const r = await adminApi.audit(Math.min(count, 200), 0)
      setItems(r.items)
      setTotal(r.total)
      setError('')
    } catch (e) {
      setError(errText(e))
    } finally {
      setBusy(false)
    }
  }, [])
  // Kapalı başlar; kayıtlar ilk açılışta çekilir
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (open && !items) load(AUDIT_PAGE)
  }, [open, items, load])

  return (
    <Card>
      <h2 className="m-0">
        <button
          type="button"
          aria-expanded={open}
          aria-controls="islem-gecmisi"
          onClick={() => setOpen((v) => !v)}
          className="-m-2 flex w-[calc(100%+1rem)] items-center gap-3 rounded-xl p-2 text-left transition-colors hover:bg-brand-soft/60 dark:hover:bg-white/5"
        >
          <span className="flex min-w-0 flex-1 flex-col gap-1">
            <span className="flex items-center gap-2 text-lg font-bold text-ink">
              <History size={19} className="text-brand" aria-hidden="true" /> İşlem geçmişi
              {items && <span className="rounded-full bg-brand-soft px-2 py-0.5 text-xs font-semibold text-brand dark:bg-white/5">{total}</span>}
            </span>
            <span className="text-sm font-normal text-muted">Yöneticilerin girişleri ve yaptığı değişiklikler, en yeniden eskiye.</span>
          </span>
          <ChevronDown
            size={20}
            aria-hidden="true"
            className={`shrink-0 text-muted transition-transform duration-300 motion-reduce:transition-none ${open ? 'rotate-180' : ''}`}
          />
        </button>
      </h2>
      {/* Açılıp kapanma: satır yüksekliği 0fr ile 1fr arasında yumuşak geçer */}
      <div
        id="islem-gecmisi"
        inert={!open}
        className={`grid transition-[grid-template-rows] duration-300 ease-out motion-reduce:transition-none ${open ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]'}`}
      >
        <div className="min-h-0 overflow-hidden">
          <div className="pt-4">
            <ErrorNote>{error}</ErrorNote>
            {!items ? (
              !error && <Loading />
            ) : items.length === 0 ? (
              <p className="m-0 text-sm text-muted">Henüz kayıt yok.</p>
            ) : (
              <ul className="m-0 flex list-none flex-col divide-y divide-line p-0">
                {items.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2.5 text-sm">
                    <span className="min-w-0 break-words text-body">
                      <strong className="text-ink">{a.user}</strong> · {a.action}
                      {a.target && <span className="text-muted"> ({a.target})</span>}
                    </span>
                    <time className="text-[13px] text-muted">{fmtDate(a.created_at)}</time>
                  </li>
                ))}
              </ul>
            )}
            {items && items.length < Math.min(total, 200) && (
              <Button size="sm" className="mt-3" loading={busy} onClick={() => load(items.length + 20)}>
                Daha fazla göster
              </Button>
            )}
          </div>
        </div>
      </div>
    </Card>
  )
}

// --------------------------------------------------------------- şifre

function PasswordCard() {
  const { notify } = useToast()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    if (next !== again) return setError('Yeni şifreler aynı değil.')
    setBusy(true)
    try {
      const r = await adminApi.changePassword(current, next)
      setCurrent('')
      setNext('')
      setAgain('')
      notify(r.detail)
    } catch (err) {
      setError(errText(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <h2 className="mt-0 mb-1 flex items-center gap-2 text-lg font-bold text-ink">
        <KeyRound size={19} className="text-brand" aria-hidden="true" /> Şifremi değiştir
      </h2>
      <p className="mt-0 mb-4 text-sm text-muted">Şifre değişince diğer cihazlardaki oturumlarınız kapanır.</p>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <Field label="Şu anki şifre" htmlFor="pw-current">
          <TextInput id="pw-current" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
        </Field>
        <Field label="Yeni şifre" htmlFor="pw-new" hint="En az 10 karakter; e-posta adınızı içermesin.">
          <TextInput id="pw-new" type="password" autoComplete="new-password" required minLength={10} maxLength={128} value={next} onChange={(e) => setNext(e.target.value)} />
        </Field>
        <Field label="Yeni şifre (tekrar)" htmlFor="pw-new2">
          <TextInput id="pw-new2" type="password" autoComplete="new-password" required value={again} onChange={(e) => setAgain(e.target.value)} />
        </Field>
        <ErrorNote>{error}</ErrorNote>
        <div>
          <Button type="submit" variant="primary" loading={busy}>
            Şifreyi değiştir
          </Button>
        </div>
      </form>
    </Card>
  )
}
