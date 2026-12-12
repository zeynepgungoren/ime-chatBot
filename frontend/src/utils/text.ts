/** Aramada büyük/küçük harf ve aksan farkını yok sayar (İ/i, ş/s…). */
export function normalize(text: string): string {
  return text.toLocaleLowerCase('tr-TR').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}
