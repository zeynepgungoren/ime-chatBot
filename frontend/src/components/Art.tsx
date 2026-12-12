/** Logo ve karşılama çizimi (dekoratif; ekran okuyuculardan gizli). */

export function LogoMark({ size = 52 }: { size?: number }) {
  return (
    <span
      aria-hidden="true"
      className="inline-flex shrink-0 items-center justify-center bg-gradient-to-br from-brand to-violet shadow-[0_6px_16px_rgba(47,91,234,0.3)]"
      style={{ width: size, height: size, borderRadius: size * 0.3 }}
    >
      <svg width={size * 0.58} height={size * 0.58} viewBox="0 0 32 32" fill="none">
        <path d="M6 8a4 4 0 0 1 4-4h12a4 4 0 0 1 4 4v9a4 4 0 0 1-4 4h-7l-6 5v-5a3 3 0 0 1-3-3z" fill="#fff" />
        <path d="M11 10v7M15 10v7M15 10h3.5M15 13.5h3M15 17h3.5" stroke="#2f5bea" strokeWidth="1.8" strokeLinecap="round" />
        <circle cx="25" cy="7" r="3" fill="#FDBA74" />
      </svg>
    </span>
  )
}

export function BotAvatar() {
  return (
    <span aria-hidden="true" className="inline-flex size-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-brand to-violet">
      <svg width="22" height="22" viewBox="0 0 32 32" fill="none">
        <path d="M6 8a4 4 0 0 1 4-4h12a4 4 0 0 1 4 4v9a4 4 0 0 1-4 4h-7l-6 5v-5a3 3 0 0 1-3-3z" fill="#fff" />
      </svg>
    </span>
  )
}

/** Takvim + onaylı belge + konuşma balonu: "takvimden ve yönergeden cevap". */
export function HeroArt() {
  return (
    <svg width="190" height="140" viewBox="0 0 190 140" aria-hidden="true" className="hidden shrink-0 sm:block xl:hidden 2xl:block">
      <ellipse cx="98" cy="130" rx="78" ry="8" fill="var(--ink)" opacity="0.07" />
      <rect x="18" y="34" width="92" height="88" rx="14" fill="var(--surface)" stroke="var(--brand-line)" />
      <path d="M18 48a14 14 0 0 1 14-14h64a14 14 0 0 1 14 14v10H18z" fill="var(--brand)" />
      <rect x="36" y="26" width="6" height="16" rx="3" fill="var(--ink)" />
      <rect x="86" y="26" width="6" height="16" rx="3" fill="var(--ink)" />
      <g fill="var(--brand-soft)" stroke="var(--brand-line)" strokeWidth="0.6">
        <rect x="30" y="68" width="14" height="12" rx="3" />
        <rect x="50" y="68" width="14" height="12" rx="3" />
        <rect x="70" y="68" width="14" height="12" rx="3" />
        <rect x="30" y="86" width="14" height="12" rx="3" />
        <rect x="70" y="86" width="14" height="12" rx="3" />
        <rect x="30" y="104" width="14" height="10" rx="3" />
        <rect x="50" y="104" width="14" height="10" rx="3" />
      </g>
      <rect x="50" y="86" width="14" height="12" rx="3" fill="#FB923C" />
      <g transform="translate(92 54) rotate(8)">
        <rect width="66" height="78" rx="10" fill="var(--surface)" stroke="var(--brand-line)" />
        <rect x="12" y="16" width="34" height="6" rx="3" fill="var(--brand)" opacity="0.45" />
        <rect x="12" y="30" width="42" height="5" rx="2.5" fill="var(--line)" />
        <rect x="12" y="41" width="38" height="5" rx="2.5" fill="var(--line)" />
        <rect x="12" y="52" width="28" height="5" rx="2.5" fill="var(--line)" />
        <circle cx="50" cy="62" r="9" fill="#16A34A" />
        <path d="m46 62 3 3 5-6" stroke="#fff" strokeWidth="2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      </g>
      <g transform="translate(112 6)">
        <path d="M0 10a10 10 0 0 1 10-10h46a10 10 0 0 1 10 10v20a10 10 0 0 1-10 10H22l-12 9v-9A10 10 0 0 1 0 30z" fill="var(--violet)" />
        <circle cx="20" cy="20" r="4" fill="#fff" />
        <circle cx="33" cy="20" r="4" fill="#fff" opacity="0.8" />
        <circle cx="46" cy="20" r="4" fill="#fff" opacity="0.6" />
      </g>
      <path d="M8 14l3 7 7 3-7 3-3 7-3-7-7-3 7-3z" fill="#FDBA74" transform="translate(4 6) scale(0.7)" />
    </svg>
  )
}
