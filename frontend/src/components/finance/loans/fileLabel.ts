export function fileLabel(n: number | null) {
  return n === 0 ? "Umowa" : n === null ? "Aneks bez numeru" : "Aneks nr " + n;
}
