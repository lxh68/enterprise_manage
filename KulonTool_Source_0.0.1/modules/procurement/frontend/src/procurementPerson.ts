// Historical orders identify the same employee by purchasing code or login.
export function procurementPerson(value?: string | null): string {
  const key = value?.trim() || ''
  if (['QL', 'PHD1'].includes(key.toUpperCase())) return '秦兰'
  return /[\u3400-\u9fff]/.test(key) ? key : '—'
}
