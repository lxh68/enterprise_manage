export const statuses = {
  draft: '草稿', submitted: '待询价', in_progress: '询价中', feedback: '已反馈报价',
  pending_customer: '待客户确认', completed: '已完成', cancelled: '已取消',
} as const
export function buyerAction(status: Status) {
  if (status === 'submitted' || status === 'in_progress') return '开始询价'
  return status === 'cancelled' ? '查看记录' : '查看方案'
}
export const statusTypes = {
  draft: 'info', submitted: 'primary', in_progress: 'primary', feedback: 'success',
  pending_customer: 'warning', completed: 'success', cancelled: 'info',
} as const
export type Status = keyof typeof statuses
export const roundNames = { 1: '报价询价', 2: '发货询价' } as const
export const outcomes = { accepted: '客户已接受', not_accepted: '客户暂未接受', follow_up: '继续沟通' } as const
export type Outcome = keyof typeof outcomes

export interface Capability {
  buy: boolean
  sales: boolean
  internal: boolean
  dual_workspace?: boolean
  currencies: string[]
  transport_methods: string[]
  inquiry_transport_methods: string[]
}

export interface Product { name: string; model: string; quantity: number }
export interface CustomerReference { id: string; label: string; address: string; destination: string; recipient: string; phone: string }
export interface ProductReference { label: string; model: string; brand: string; has_pdf: boolean }
export interface Requirement {
  customer: string; customer_id: string; address: string; destination: string; recipient: string; phone: string
  boxes: number; weight: string; weight_unit: string; volume: string; volume_unit: string
  transport: string; items: Product[]; notes: string; source: string; external_id: string
}
export interface Summary {
  id: string; number: string; round: 1 | 2; owner: string; status: Status; revision: number
  customer: string; destination: string; transport: string; boxes: number; weight: string; weight_unit: string
  customer_price: string | null; currency: string | null; submitted_at: string; created_at: string
  baseline_pending: boolean
}
export interface Attachment { id: string; filename: string; mime: string }
export interface ProductAttachment extends Attachment { model: string }
export interface ProductUpload { model: string; file: File; source: string }
export interface FileContent { filename: string; mime: string; content: string }
export interface Upload { name: string; content: string }
export interface ChannelFields {
  provider: string; name: string; transport: string; contact: string; phone: string; coverage: string; notes: string
}
export interface Channel extends ChannelFields { id: string; enabled: boolean; revision: number; updated_at: string }
export interface QuoteFields {
  channel_id: string; transport: string; base: string; extras: string; currency: string; fee_scope: string
  transit: string; valid_until: string; quoted_at: string; service: string; notes: string
  source_reply?: string; cost_pending?: boolean; carrier_name?: string
}
export interface Quote extends QuoteFields {
  id: string; cost: string; calculated: string; channel: ChannelFields; files: Attachment[]
  replaced: boolean; published: boolean; supersedes: string | null
  comparison_issue?: string
}
export interface Solution { provider: string; channel: string; transit: string; transport: string; valid_until: string; service: string }
export interface Confirmation { id: string; outcome: Outcome; note: string; actor: string; created_at: string; files: Attachment[] }
export interface QuoteVersion {
  id: string; version: number; usable_until: string; actor: string; created_at: string; currency: string | null; solution: Solution | null
  original: string | null; effective: string | null; pending: string | null; difference: string | null
  baseline_pending: boolean; confirmations: Confirmation[]
  quote_id?: string; baseline_cost?: string | null; cost?: string; cost_difference?: string | null; exception?: string
}
export interface Inquiry extends Summary {
  shipment_cost?: boolean
  notification?: { status: string; error: string; text: string }
  requirement: Requirement; orders: string[]; files: Attachment[]; product_images?: ProductAttachment[]; versions: QuoteVersion[]
  feedback_preview?: { amount: string | null; pending: boolean; exception: string; text?: string }; quotes?: Quote[]; selected_quote?: string | null; release?: { allowed: boolean; reasons: string[] }
}
export interface AuditItem { id: number; action: string; actor: string; created_at: string; reference?: string }
export interface Page<T> { items: T[]; total: number }
export interface InquiryPage extends Page<Summary> { stats: Record<Status, number> }

export function blankRequirement(): Requirement {
  return { customer: '', customer_id: '', address: '', destination: '', recipient: '', phone: '', boxes: 0, weight: '0', weight_unit: 'kg',
    volume: '0', volume_unit: 'm³', transport: '', items: [], notes: '', source: '', external_id: '' }
}

export function amount(value: string | null | undefined, currency?: string | null) {
  return value == null || !currency ? '—' : `${value} ${currency}`
}

export function formatTime(value: string) {
  return value ? new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Shanghai' })
    .format(new Date(value)) : '—'
}

export function localDateTime(value = new Date().toISOString()) {
  const parts = new Intl.DateTimeFormat('sv-SE', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Shanghai' })
    .format(new Date(value))
  return parts.replace(' ', 'T')
}

export function encodeImage(file: File): Promise<Upload> {
  if (!/\.(png|jpe?g)$/i.test(file.name) || !file.size || file.size > 5 * 1024 * 1024) {
    return Promise.reject(new Error('请选择不超过 5 MB 的 PNG 或 JPEG 图片'))
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('无法读取图片'))
    reader.onload = () => resolve({ name: file.name, content: String(reader.result).split(',')[1] })
    reader.readAsDataURL(file)
  })
}
