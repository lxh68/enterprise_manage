const digits = '零壹贰叁肆伍陆柒捌玖'
const places = ['', '拾', '佰', '仟']
const groups = ['', '万', '亿', '兆']

function groupInWords(group: string) {
  let result = ''
  let pendingZero = false
  for (let i = 0; i < group.length; i++) {
    const digit = Number(group[i])
    if (digit === 0) {
      pendingZero = !!result
    } else {
      if (pendingZero) result += digits[0]
      result += digits[digit]! + places[group.length - i - 1]!
      pendingZero = false
    }
  }
  return result
}

// Convert the exact amount already printed on the document; do not recompute line totals.
export function payableRmbInWords(display: string | number): string {
  if (typeof display !== 'string') return ''
  const match = /^CNY\s+((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+))\.([0-9]{2})$/.exec(display)
  if (!match) return ''
  const integer = match[1]!.replaceAll(',', '').replace(/^0+(?=\d)/, '')
  const parts = integer.match(/\d{1,4}(?=(?:\d{4})*$)/g) ?? []
  if (parts.length > groups.length) return ''
  let words = ''
  let skippedGroup = false
  parts.forEach((part, index) => {
    if (Number(part) === 0) {
      skippedGroup = !!words
      return
    }
    if (words && (skippedGroup || Number(part) < 1000)) words += digits[0]
    words += groupInWords(part) + groups[parts.length - index - 1]!
    skippedGroup = false
  })
  const [jiao, fen] = [...match[2]!].map(Number) as [number, number]
  const fraction = (jiao ? digits[jiao]! + '角' : '') + (fen ? (jiao || integer === '0' ? '' : digits[0]) + digits[fen]! + '分' : '')
  return (words || digits[0]) + '元' + (fraction || '整')
}

export function amountInWords(amount: number, currency: string) {
  const decimal = amount.toFixed(2)
  if (currency === 'CNY') return payableRmbInWords('CNY ' + decimal)
  if (currency !== 'USD') throw new Error('付款单币种不受支持')
  const [dollars, cents] = decimal.split('.')
  const integerWords = (n: string) => payableRmbInWords('CNY ' + n + '.00').replace(/元整$/, '')
  return integerWords(dollars!) + '美元' + (Number(cents) ? integerWords(String(Number(cents))) + '美分' : '整')
}
