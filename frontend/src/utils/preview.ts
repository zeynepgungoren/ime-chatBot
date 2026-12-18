import type { Template } from './api'

const OFFICE_EXTENSIONS = ['doc', 'docx', 'ppt', 'pptx', 'xls', 'xlsx']

/**
 * Belgenin sayfa içinde gösterilebilecek önizleme adresi; gösterilemiyorsa null.
 *
 * Word/PowerPoint/Excel dosyaları Microsoft'un çevrimiçi görüntüleyicisiyle, Google
 * Drive/Dokümanlar bağlantıları Google'ın önizleme sayfasıyla açılır. Sıradan web
 * sayfaları (ör. fakültenin sayfası) başka sitede gösterilmeyi engellediği için
 * önizlenmez; onlar "Aç" ile yeni sekmede açılır. Arka uçtaki CSP frame-src de
 * yalnızca bu iki görüntüleyiciye izin verir.
 */
export function previewUrl(t: Template): string | null {
  let url: URL
  try {
    url = new URL(t.file_path)
  } catch {
    return null
  }
  if (url.protocol !== 'https:') return null

  const google = url.pathname.match(/^\/(file|document|presentation|spreadsheets)\/d\/([\w-]+)/)
  if (google && (url.hostname === 'drive.google.com' || url.hostname === 'docs.google.com')) {
    const [, kind, id] = google
    return kind === 'file'
      ? `https://drive.google.com/file/d/${id}/preview`
      : `https://docs.google.com/${kind}/d/${id}/preview`
  }

  const ext = url.pathname.split('.').pop()?.toLowerCase() ?? ''
  const format = t.file_format.toLowerCase()
  if (OFFICE_EXTENSIONS.includes(ext) || OFFICE_EXTENSIONS.includes(format)) {
    return `https://view.officeapps.live.com/op/embed.aspx?src=${encodeURIComponent(t.file_path)}`
  }
  return null
}
