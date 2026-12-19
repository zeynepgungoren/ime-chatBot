/** Yönetici API'si (/admin/api). Oturum HttpOnly çerezde; her istekte CSRF başlığı gider. */

export type AdminUser = {
  id: number
  email: string
  name: string
  is_active: boolean
  has_password: boolean
  totp_enabled: boolean
  created_at: string
  last_login_at: string | null
  recovery_codes_left?: number
  must_set_up_2fa?: boolean
}

export type AuditEntry = { id: number; created_at: string; user: string; action: string; target: string | null }

export type NightlyRun = {
  id: number
  trigger: string
  started_at: string
  finished_at: string | null
  has_error: boolean
  report: Record<string, unknown> | null
}

export type Summary = {
  questions: { total: number; answered: number; unanswered: number }
  daily: { date: string; total: number; answered: number; unanswered: number }[]
  faq: { total: number; hidden: number; awaiting: number }
  forwarded_pending: number
  feedback_unread: number
  last_nightly_run: NightlyRun | null
  nightly_running: boolean
}

export type Faq = {
  id: number
  category: string
  question: string
  answer: string
  sources: string[]
  ask_count: number
  is_approved: boolean
  awaiting_approval: boolean
  is_manual: boolean
  is_stale: boolean
  needs_review: boolean
  edited_at: string | null
  updated_at: string | null
  last_asked_at: string | null
}

export type QuestionLog = {
  id: number
  question: string
  answer: string
  sources: string[]
  is_answered: boolean
  created_at: string
  faq: Faq | null
  forward: { status: string; answer_channel: string | null } | null
}

export type Forward = {
  id: number
  question: string
  email: string | null
  status: 'bekliyor' | 'cevaplandi' | 'kapatildi'
  created_at: string
  answered_at: string | null
  email_sent_at: string | null
  email_error: string | null
  answer: string | null
  answer_channel: 'sss' | 'eposta' | null
  faq: { id: number; question: string; answer: string } | null
}

export type Feedback = {
  id: number
  rating: 'hata' | 'genel'
  reason: string | null
  reason_label: string | null
  comment: string | null
  question: string | null
  answer: string | null
  created_at: string
  read_at: string | null
  notified_at: string | null
}

export type LinkResult = { user: AdminUser; emailed: boolean; link: string | null }
export type LoginResult = AdminUser | { totp_required: true; challenge: string }

export class AdminApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

/** Oturum bitince (401) uygulama giriş ekranına döner. */
let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

async function call<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/admin/api${path}`, {
      method: init.method ?? 'GET',
      credentials: 'same-origin',
      headers: {
        'X-Requested-With': 'ime-admin',
        ...(init.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    })
  } catch {
    throw new AdminApiError('Sunucuya ulaşılamadı. Bağlantınızı kontrol edin.', 0)
  }
  if (res.status === 401 && !path.startsWith('/auth/')) {
    onUnauthorized()
    throw new AdminApiError('Oturumunuz sona erdi, tekrar giriş yapın.', 401)
  }
  if (!res.ok) {
    let detail = `Bir hata oluştu (${res.status}).`
    try {
      const data = await res.json()
      if (typeof data.detail === 'string') detail = data.detail
      else if (res.status === 422) detail = 'Girilen değerleri kontrol edin.'
    } catch {
      /* gövde yok */
    }
    throw new AdminApiError(detail, res.status)
  }
  return res.json() as Promise<T>
}

const post = <T>(path: string, body?: unknown) => call<T>(path, { method: 'POST', body })

export const adminApi = {
  // giriş ve hesap
  me: () => call<AdminUser>('/auth/me'),
  login: (email: string, password: string) => post<LoginResult>('/auth/login', { email, password }),
  loginTotp: (challenge: string, code: string) => post<AdminUser>('/auth/login/totp', { challenge, code }),
  logout: () => post<{ detail: string }>('/auth/logout'),
  forgot: (email: string) => post<{ detail: string }>('/auth/forgot', { email }),
  setPassword: (token: string, password: string) => post<{ detail: string }>('/auth/set-password', { token, password }),
  changePassword: (current_password: string, new_password: string) =>
    post<{ detail: string }>('/auth/password', { current_password, new_password }),
  totpSetup: () => post<{ secret: string; uri: string; qr_svg: string }>('/auth/totp/setup'),
  totpEnable: (code: string) => post<{ recovery_codes: string[]; user: AdminUser }>('/auth/totp/enable', { code }),
  totpDisable: (password: string, code: string) => post<AdminUser>('/auth/totp/disable', { password, code }),

  // yöneticiler
  users: () => call<AdminUser[]>('/users'),
  addUser: (name: string, email: string) => post<LinkResult>('/users', { name, email }),
  sendLink: (id: number) => post<LinkResult>(`/users/${id}/link`),
  setUserActive: (id: number, is_active: boolean) => call<AdminUser>(`/users/${id}`, { method: 'PATCH', body: { is_active } }),
  resetUser2fa: (id: number) => post<AdminUser>(`/users/${id}/reset-2fa`),
  audit: (limit: number, offset: number) => call<{ total: number; items: AuditEntry[] }>(`/audit?limit=${limit}&offset=${offset}`),
  deleteUser: (id: number) => call<{ detail: string }>(`/users/${id}`, { method: 'DELETE' }),

  // özet
  summary: (days = 14) => call<Summary>(`/summary?days=${days}`),

  // soru-cevap kayıtları ve SSS
  questions: (params: Record<string, string>) =>
    call<{ total: number; items: QuestionLog[] }>(`/questions?${new URLSearchParams(params)}`),
  updateFaq: (faqId: number, body: Partial<{ is_approved: boolean; answer: string; question: string }>) =>
    call<Faq>(`/faq/${faqId}`, { method: 'PATCH', body }),
  openFaqFromLog: (logId: number, body: Partial<{ is_approved: boolean; answer: string; question: string }>) =>
    post<Faq>(`/questions/${logId}/faq`, body),
  restoreBotAnswer: (faqId: number) => post<Faq>(`/faq/${faqId}/restore-bot-answer`),
  deleteQuestion: (logId: number) => call<{ faq: Faq | null; copies_deleted: number; pending_copies: number }>(`/questions/${logId}`, { method: 'DELETE' }),

  // danışmana iletilen sorular
  forwarded: (status: string) => call<Forward[]>(`/forwarded?status=${encodeURIComponent(status)}`),
  answerForward: (id: number, answer: string, question: string, channel: 'sss' | 'eposta') =>
    post<Forward>(`/forwarded/${id}/answer`, { answer, question, channel }),
  closeForward: (id: number) => post<Forward>(`/forwarded/${id}/close`),
  resendForwardEmail: (id: number) => post<Forward>(`/forwarded/${id}/resend-email`),
  deleteForward: (id: number) => call<{ detail: string }>(`/forwarded/${id}`, { method: 'DELETE' }),

  // geri bildirimler
  feedback: (unread: boolean) => call<Feedback[]>(`/feedback${unread ? '?unread=true' : ''}`),
  markFeedback: (id: number, read: boolean) => post<Feedback>(`/feedback/${id}/read?read=${read}`),
  markAllFeedback: () => post<{ updated: number }>('/feedback/read-all'),
  deleteFeedback: (id: number) => call<{ detail: string }>(`/feedback/${id}`, { method: 'DELETE' }),

  // gece görevi
  nightlyRuns: () => call<NightlyRun[]>('/nightly-runs?limit=20'),
  runNightly: () => post<{ status: string }>('/nightly/run'),
}

/** Sunucu UTC kaydeder (saat dilimi bilgisi olmadan): yerel saate çevirir. */
export function toDate(iso: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : `${iso}Z`)
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  return toDate(iso).toLocaleString('tr-TR', { dateStyle: 'medium', timeStyle: 'short' })
}

/** "3 dk önce", "dün 14:20" gibi kısa göreli zaman; eskiyse tarih. */
export function fmtRelative(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = toDate(iso)
  const diff = (Date.now() - d.getTime()) / 1000
  if (diff < 60) return 'az önce'
  if (diff < 3600) return `${Math.floor(diff / 60)} dk önce`
  if (diff < 86400) return `${Math.floor(diff / 3600)} sa önce`
  if (diff < 7 * 86400) return `${Math.floor(diff / 86400)} gün önce`
  return d.toLocaleDateString('tr-TR', { day: 'numeric', month: 'short', year: 'numeric' })
}
