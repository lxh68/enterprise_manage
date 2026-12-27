export interface DemandLine {
  id: string
  code: string
  name: string
  brand: string
  model: string
  spec: string
  quantity: number
  unit: string
  price: number | null
  amount: number | null
  deliveryDate: string
  imageUrl?: string
}

export interface PiAttachment {
  fileName: string
  originalPdf?: boolean
  documentId?: string
  invoiceNo?: string
  amounts?: {
    currency: string
    total: number
    fees: { label: string; amount: number }[]
  }
}

export interface Demand {
  orderNo: string
  customer: string
  country: string
  salesperson: string
  tradeTerms: string
  shippingMethod: string
  destination: string
  deliveryDate: string
  status: '待采购' | '采购中' | '采购完成'
  currency: string
  cnyRate?: number | null
  productTotal: number | null
  pi?: PiAttachment
  lines: DemandLine[]
}

export const reviewDemands: Demand[] = [
  {
    orderNo: 'DEMO-PI-001', customer: '远洋电子（样例）', country: '加拿大', salesperson: '李晓',
    tradeTerms: 'EXW', shippingMethod: '快递', destination: '多伦多', deliveryDate: '2026-11-25',
    status: '待采购', currency: 'USD', productTotal: 3400,
    pi: { fileName: 'DEMO-PI-001.pdf', amounts: { currency: 'USD', total: 3555, fees: [{ label: '运费', amount: 120 }, { label: '银行手续费', amount: 35 }] } },
    lines: [
      { id: 'l-01', code: 'DEMO-P001', name: '开关电源', brand: 'MEAN WELL', model: 'IRM-20-24', spec: '24 V / 20 W', quantity: 600, unit: '个', price: 5.25, amount: 3150, deliveryDate: '2026-11-25' },
      { id: 'l-02', code: 'DEMO-P002', name: '导轨电源', brand: 'MEAN WELL', model: 'HDR-30-24', spec: '24 V / 30 W', quantity: 20, unit: '个', price: 12.5, amount: 250, deliveryDate: '2026-11-27' },
    ],
  },
  {
    orderNo: 'DEMO-PI-002', customer: '北辰工业（样例）', country: '德国', salesperson: '王琳',
    tradeTerms: 'FCA', shippingMethod: '空运', destination: '法兰克福', deliveryDate: '2026-11-27',
    status: '采购中', currency: 'USD', productTotal: 864,
    pi: { fileName: 'DEMO-PI-002.pdf', amounts: { currency: 'USD', total: 928, fees: [{ label: '运费', amount: 64 }] } },
    lines: [
      { id: 'l-03', code: 'DEMO-P003', name: '导轨电源', brand: 'MEAN WELL', model: 'NDR-120-24', spec: '24 V / 120 W', quantity: 24, unit: '个', price: 36, amount: 864, deliveryDate: '2026-11-27' },
    ],
  },
  {
    orderNo: 'DEMO-PI-003', customer: '南岸自动化（样例）', country: '澳大利亚', salesperson: '李晓',
    tradeTerms: 'FOB', shippingMethod: '海运', destination: '悉尼', deliveryDate: '2026-12-02',
    status: '待采购', currency: 'USD', productTotal: 210,
    lines: [
      { id: 'l-04', code: 'DEMO-P001', name: '开关电源', brand: 'MEAN WELL', model: 'IRM-20-24', spec: '24 V / 20 W', quantity: 40, unit: '个', price: 5.25, amount: 210, deliveryDate: '2026-12-02' },
    ],
  },
  {
    orderNo: 'DEMO-PI-004', customer: '星港电气（样例）', country: '新加坡', salesperson: '王琳',
    tradeTerms: 'EXW', shippingMethod: '快递', destination: '新加坡', deliveryDate: '2026-12-04',
    status: '采购完成', currency: 'USD', productTotal: 240,
    pi: { fileName: 'DEMO-PI-004.pdf', amounts: { currency: 'USD', total: 260, fees: [{ label: '银行手续费', amount: 20 }] } },
    lines: [
      { id: 'l-05', code: 'DEMO-P005', name: '开关电源', brand: 'MEAN WELL', model: 'LRS-35-12', spec: '12 V / 35 W', quantity: 30, unit: '个', price: 8, amount: 240, deliveryDate: '2026-12-04' },
    ],
  },
]
