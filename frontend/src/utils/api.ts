/** Backend (FastAPI) ile konuşan küçük yardımcılar ve yanıt tipleri. */

export type Template = { name: string; file_path: string; file_format: string }

export type FaqItem = {
  id: number
  category: string
  question: string
  answer: string
  ask_count: number
  is_manual: boolean
}

export type ForwardOffer = { question: string; token: string }

export type ChatResponse = {
  /** Sorunun kaydedilen (düzeltilmiş, kişisel verisi gizlenmiş) hâli */
  logged_question?: string
  answer: string
  sources: string[]
  templates: Template[]
  forward?: ForwardOffer
  /** Cevap, SSS'de yayımlanmış aynı sorunun cevabından verildi */
  from_faq?: boolean
}

export type CalendarEvent = { date: string; title: string }
export type CalendarPhase = { key: string; label: string; start: string; end: string }
export type Calendar = {
  academic_year: string | null
  term: string
  updated: string | null
  ime_start: string | null
  ime_end: string | null
  events: CalendarEvent[]
  phases: CalendarPhase[]
}

export type HistoryTurn = { question: string; answer: string }

/** Hata: kullanıcıya gösterilecek metin + (varsa) benzer SSS önerileri. */
export class ApiError extends Error {
  status: number
  suggestions: FaqItem[]
  constructor(message: string, status: number, suggestions: FaqItem[] = []) {
    super(message)
    this.status = status
    this.suggestions = suggestions
  }
}

const NETWORK_ERROR = 'Sunucuya ulaşılamadı. İnternet bağlantınızı kontrol edin.'

function statusText(status: number): string {
  if (status === 409) return 'Önceki sorunuz hâlâ cevaplanıyor. Cevap geldikten sonra yeni soru sorabilirsiniz.'
  if (status === 429) return 'Çok sık istek gönderildi. Lütfen biraz bekleyip tekrar deneyin.'
  if (status === 503) return 'Asistan şu anda yoğun. Lütfen birkaç dakika sonra tekrar deneyin.'
  if (status === 400 || status === 422) return 'İstek gönderilemedi. Lütfen yazdıklarınızı kontrol edin.'
  return 'Bir hata oluştu. Lütfen daha sonra tekrar deneyin.'
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch {
    throw new ApiError(NETWORK_ERROR, 0)
  }
  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    /* gövde yok */
  }
  if (!res.ok) {
    const b = (body ?? {}) as { detail?: unknown; suggestions?: unknown }
    const detail = typeof b.detail === 'string' && b.detail ? b.detail : statusText(res.status)
    const suggestions = Array.isArray(b.suggestions) ? (b.suggestions as FaqItem[]) : []
    throw new ApiError(detail, res.status, suggestions)
  }
  return body as T
}

function postJson<T>(url: string, data: unknown, headers: Record<string, string> = {}) {
  return request<T>(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify(data),
  })
}

/** Tarayıcıyı tanıtan kimlik (bütün sekmelerde ortak). Sunucu, bir soru
 *  cevaplanırken aynı kimlikten gelen ikinci soruyu reddeder. */
function clientId(): string {
  const KEY = 'ime-client-id'
  try {
    let id = localStorage.getItem(KEY)
    if (!id) {
      id = crypto.randomUUID()
      localStorage.setItem(KEY, id)
    }
    return id
  } catch {
    return ''
  }
}
const CLIENT_ID = clientId()

export const api = {
  chat: (question: string, history: HistoryTurn[]) =>
    postJson<ChatResponse>('/chat', { question, history }, CLIENT_ID ? { 'X-Client-Id': CLIENT_ID } : {}),
  forward: (offer: ForwardOffer, email: string | null) =>
    postJson<{ detail: string; id: number }>('/chat/forward', { ...offer, email }),
  feedback: (data: {
    rating: 'hata' | 'genel'
    reason?: string | null
    comment?: string | null
    question?: string
    answer?: string
  }) => postJson<{ detail: string }>('/chat/feedback', data),
  faq: () => request<FaqItem[]>('/faq'),
  templates: () => request<Template[]>('/templates'),
  calendar: () => request<Calendar>('/calendar'),
  health: () => request<{ status: string }>('/health'),
}

/** Sayfada PDF verilmez: yalnızca doldurulacak şablonlar (Word, PowerPoint…) gösterilir. */
export function isShownTemplate(t: Template): boolean {
  return t.file_format.toLowerCase() !== 'pdf' && !t.file_path.toLowerCase().split('?')[0].endsWith('.pdf')
}

/** Resmi İME sayfası (bölüm sitesi). */
export const IME_PAGE_URL = 'https://ceng.balikesir.edu.tr/isletmede-mesleki-egitim'
