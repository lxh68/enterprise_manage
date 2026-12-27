import type { Requirement } from './quotation'

export function qqInquiry(number: string, cargo: Requirement) {
  return [
    `询价编号：${number}`,
    `目的地：${cargo.destination}`,
    `详细地址：${cargo.address}`,
    `总重量：${cargo.weight} ${cargo.weight_unit}`,
    ...(cargo.boxes ? [`件数：${cargo.boxes} 箱`] : []),
    ...(Number(cargo.volume) > 0 ? [`总体积：${cargo.volume} ${cargo.volume_unit}`] : []),
    ...(cargo.transport.trim() ? [`运输方式：${cargo.transport}`] : []),
    '麻烦查一下价格、预计到货时间和物流渠道，注明是否含税或有其他附加费。回复请带询价编号。',
  ].join('\n')
}

function unique(values: string[]) {
  const distinct = [...new Set(values.filter(Boolean))]
  return distinct.length === 1 ? distinct[0] : ''
}

export function parseQqQuote(raw: string, currencies: string[]) {
  const text = raw.normalize('NFKC')
  const clauses = text.split(/[\n;；，、]+|,(?!\d)/).map(part => part.trim())
  const currencyNames: Record<string, string> = {
    '人民币': 'CNY', 'RMB': 'CNY', '元': 'CNY', '¥': 'CNY', '美元': 'USD',
    '美金': 'USD', 'US$': 'USD', '澳元': 'AUD', '澳币': 'AUD', 'A$': 'AUD',
    '欧元': 'EUR', '英镑': 'GBP', '港币': 'HKD', '港元': 'HKD', '日元': 'JPY',
    '加元': 'CAD', '新加坡元': 'SGD',
  }
  const symbols = [...Object.keys(currencyNames), ...currencies].sort((a, b) => b.length - a.length)
    .map(name => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')
  const number = '[0-9]+(?:,[0-9]{3})*(?:\\.[0-9]+)?'
  const money = new RegExp(`(${symbols})\\s*(${number})|(${number})\\s*(${symbols})`, 'gi')
  const isUnitRate = (line: string) => /(?:\/\s*(?:kg|kgs|公斤|千克|箱|件)|每\s*(?:公斤|千克|箱|件)|单价|起步|起价|[0-9]\s*[-~～至]\s*[0-9]+\s*(?:元|人民币|[A-Z]{3}))/i.test(line)
  const isExtra = (line: string) => /^(?:附加费|偏远费|燃油费|关税|税费|手续费)/.test(line)
  const isTotal = (line: string) => /(?:总价|合计|总费用|总运费|到门价)\s*[:：]?/.test(line)
  const prices = clauses.flatMap(line => isUnitRate(line) ? [] : [...line.matchAll(money)]
    .filter(match => !/\d\s*[-~～至–—]\s*$/.test(line.slice(0, match.index))
      && !/^\s*[-~～至–—]\s*\d/.test(line.slice(match.index + match[0].length)))
    .map(match => {
      const name = (match[1] || match[4]).toUpperCase()
      return { line, amount: (match[2] || match[3]).replaceAll(',', ''), currency: currencyNames[name] || name }
    }))
  const totals = prices.filter(price => isTotal(price.line))
  const bases = totals.length ? totals : prices.filter(price => !isExtra(price.line))
  const base = unique(bases.map(price => price.amount))
  const currency = unique(bases.map(price => price.currency))
  const extras = prices.filter(price => isExtra(price.line) && !isTotal(price.line))
  const knownExtra = !totals.length && extras.length === 1 && extras[0]?.currency === currency
  const hasSeparateFees = /另算|另计|另付|另收|额外|未含|不含|税费待定|偏远待查|附加费待定|费用待确认/.test(text)
  const feeTerms = [...new Set(text.match(/(?:含税|包税|不含税|未含税|税费另[算计付收]|偏远费另[算计付收]|燃油费另[算计付收]|含燃油费|含偏远费|全包|一口价)/g) || [])]
  const transit = unique(clauses.flatMap(line => {
    const label = line.match(/^(?:预计)?(?:到货时间|送达时间|到货|到达|时效)\s*[:：]\s*(.+)$/)?.[1]
    const span = line.match(/(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}月\d{1,2}[日号]|\d+(?:\s*[-~～至–—]\s*\d+)?\s*(?:个?工作日|个?自然日|天|小时))/)?.[0]
    return [label || span || '']
  }))
  const carriers = [...new Set(text.match(/\b(?:DHL|FedEx|TNT|UPS)\b/gi)?.map(carrier => carrier.toUpperCase()) || [])]
  const transport = unique([
    ...carriers.map(carrier => `快递（${carrier === 'FEDEX' ? 'FedEx' : carrier}）`),
    ...[...text.matchAll(/(海运|空运)\s*(DDP)?|陆运|快递/gi)]
      .filter(match => match[0] !== '快递' || !carriers.length)
      .map(match => match[2] ? match[1] + 'DDP' : match[0]),
  ])
  const service = clauses.filter(line => /^(?:物流信息|物流渠道|渠道|服务说明|服务)\s*[:：]/.test(line))
    .map(line => line.split(/[:：]/).slice(1).join('：').trim()).join('；')
  return {
    base, currency, transit, transport, service,
    extras: knownExtra ? extras[0]!.amount : '0',
    fee_scope: feeTerms.join('、') || (hasSeparateFees ? '有费用需另行确认' : ''),
    cost_pending: !base || !currency || (extras.length > 0 && !knownExtra)
      || hasSeparateFees || !feeTerms.length || clauses.some(isUnitRate),
  }
}
