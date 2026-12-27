import type { Demand, DemandLine, PiAttachment } from './demandReview'
import type { ReviewState } from './workflowReview'

export type PageId = 'demands' | 'summary' | 'suppliers' | 'supplier-lists' | 'payments' | 'receipts' | 'orders'
export interface ModuleInfo { module: string; pages: Record<PageId, string>; actor: string; live_sales_orders?: boolean; persistent_workflow?: boolean; can_approve_payments?: boolean; can_record_payments?: boolean; can_purchase?: boolean }
export type SalesOrderSummary = Pick<Demand, 'orderNo' | 'customer' | 'salesperson' | 'deliveryDate'>
type SalesOrderLine = Omit<DemandLine, 'amount' | 'price' | 'quantity'> & {
  amount: number | null; price: number | null; quantity: number | null
}
export type SalesOrder = Omit<Demand, 'status' | 'cnyRate' | 'productTotal' | 'lines'> & {
  status?: never; cnyRate: number | null; productTotal: number | null; lines: SalesOrderLine[]
}
export interface PiPage {
  page: number
  pages: number
  image: string
  invoiceNo?: string
  amounts?: PiAttachment['amounts']
}
export interface EmptyList { page: PageId; items: unknown[]; total: number; status: 'development' }
export interface PurchaseAttachmentInput { name: string; content: string }
export interface PurchaseAttachment { id: string; name: string; size: number }
export type AttachmentPreview =
  | { kind: 'pdf'; image: string; page: number; pages: number }
  | { kind: 'image'; image: string }
  | { kind: 'sheet'; sheets: string[]; page: number; rows: string[][]; limited: boolean }
  | { kind: 'word'; blocks: ({ text: string } | { rows: string[][] })[]; limited: boolean }
  | { kind: 'unsupported' }
export interface SupplierFields {
  name: string
  tax_id: string
  address: string
  contact: string
  phone: string
}
export interface SupplierRecord extends SupplierFields {
  id: string
  version: number
}
export interface SupplierQuote {
  supplier_id: string
  supplier: string
  available: number | null
  unit_price: number | null
  currency: string
  arrival_date: string
  updated_at: string
}
type SupplierAction = 'suppliers.list' | 'suppliers.create' | 'suppliers.update'
type WorkflowAction = 'create' | 'revise_purchase' | 'adopt_purchase' | 'upload_contract' | 'apply_payment' | 'review_payment' | 'pay' | 'receive' | 'direct_ship' | 'sign_direct' | 'archive' | 'ship' | 'reduce'
interface Reply<T> { ok: boolean; result?: T; message?: string }

async function call<T>(action: 'health' | 'info' | 'list' | SupplierAction
  | 'demands.sales_orders' | 'demands.sales_order' | 'demands.sales_order_pi' | 'demands.quotes' | 'demands.save_quote'
  | `workflow.${WorkflowAction | 'read' | 'attachment' | 'attachment_preview'}`, data: Record<string, unknown> = {}): Promise<T> {
  if (!window.tkwry) throw new Error('请在 KULON TOOL 桌面工作台打开采购模块')
  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      const reply = await window.tkwry.invoke('procurement_rpc', { payload: { action, data } }) as Reply<T>
      if (!reply?.ok) throw new Error(reply?.message || '采购服务请求失败')
      return reply.result as T
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason)
      if (attempt < 3 && /rpc cancelled by navigation/i.test(message)) {
        await new Promise(resolve => setTimeout(resolve, 150 * (attempt + 1)))
        continue
      }
      throw reason
    }
  }
  throw new Error('采购服务请求失败')
}

export const procurementApi = {
  info: () => call<ModuleInfo>('info'),
  list: (page: PageId) => call<EmptyList>('list', { page }),
  health: () => call<{module: string; ready: boolean; schema_version: number}>('health'),
  salesOrders: (query: string, offset: number, limit: number) =>
    call<{ items: SalesOrderSummary[]; total: number }>('demands.sales_orders', { query, offset, limit }),
  salesOrder: (orderNo: string) => call<SalesOrder | null>('demands.sales_order', { order_no: orderNo }),
  salesOrderPi: (orderNo: string, page: number) =>
    call<PiPage>('demands.sales_order_pi', { order_no: orderNo, pdf_page: page }),
  quotes: (code: string) => call<{ items: SupplierQuote[] }>('demands.quotes', { product_code: code }),
  saveQuote: (code: string, quote: Omit<SupplierQuote, 'supplier' | 'updated_at'>) =>
    call<{ saved: boolean }>('demands.save_quote', { product_code: code, ...quote }),
  workflow: {
    previewAttachment: async (source: { file: PurchaseAttachmentInput } | { purchaseNo: string; attachmentId: string } | { batchId: string; photoId: string }, index: number) => {
      try {
        return await call<AttachmentPreview>('workflow.attachment_preview', { ...source, index })
      } catch (error) {
        if (error instanceof Error && error.message === '不支持的采购操作') {
          throw new Error('当前客户端或采购服务尚未加载附件预览功能。请先处理未提交的采购单，再重启 KULON Tool 后重试。')
        }
        throw error
      }
    },
    downloadAttachment: async (purchaseNo: string, attachmentId: string) => {
      const attachment = await call<PurchaseAttachmentInput>('workflow.attachment', { purchaseNo, attachmentId })
      const reply = await window.tkwry?.invoke('procurement_save_attachment', { payload: attachment }) as
        { ok: boolean; saved?: boolean; message?: string } | undefined
      if (!reply?.ok) throw new Error(reply?.message || '无法保存采购单附件')
      return reply.saved === true
    },
    downloadDeliveryPhoto: async (batchId: string, photoId: string) => {
      const attachment = await call<PurchaseAttachmentInput>('workflow.attachment', { batchId, photoId })
      const reply = await window.tkwry?.invoke('procurement_save_attachment', { payload: attachment }) as
        { ok: boolean; saved?: boolean; message?: string } | undefined
      if (!reply?.ok) throw new Error(reply?.message || '无法保存交付凭证照片')
      return reply.saved === true
    },
    read: (revision?: number) =>
      call<{ revision: number; state: ReviewState | null; orderViews?: string[] }>('workflow.read',
        revision === undefined ? {} : { revision }),
    submit: (action: WorkflowAction, requestId: string, input: Record<string, unknown>) =>
      call<{ id: string; message: string }>(`workflow.${action}`, { request_id: requestId, input }),
  },
  suppliers: {
    async list(query: string, offset: number, limit: number) {
      const result = await call<{ items: SupplierRecord[]; total: number }>('suppliers.list', { query, offset, limit })
      if (!result || !Array.isArray(result.items) || !Number.isInteger(result.total) || result.total < 0) {
        throw new Error('供应商服务返回格式异常，请刷新列表')
      }
      return result
    },
    create: (id: string, supplier: SupplierFields) =>
      call<SupplierRecord>('suppliers.create', { id, supplier }),
    update: (id: string, version: number, supplier: SupplierFields) =>
      call<SupplierRecord>('suppliers.update', { id, version, supplier }),
  },
}
