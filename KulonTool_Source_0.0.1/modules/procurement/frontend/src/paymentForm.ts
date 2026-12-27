import { procurementPerson } from './procurementPerson'
import type { PurchaseList } from './workflowReview'
import { amountInWords } from './components/purchaseAmountDisplay'

export async function savePaymentForm(order: PurchaseList | undefined, applicationId: string | undefined) {
  const payment = order?.paymentRequest
  if (!order || !payment || payment.id !== applicationId || !payment.supplierBankAccount) {
    throw new Error('请刷新采购订单，查看已提交的付款申请')
  }
  const payload = {
    purchaseNo: order.id, supplier: order.supplier, buyer: procurementPerson(order.buyerCode), applicant: procurementPerson(payment.applicant),
    appliedAt: payment.appliedAt, supplierBankAccount: payment.supplierBankAccount,
    amount: payment.amount, currency: payment.currency, amountWords: amountInWords(payment.amount, payment.currency),
    method: payment.requestedMethod || '', note: payment.note, memo: payment.bankMemo || '',
  }
  const reply = await window.tkwry?.invoke('procurement_save_payment_form', { payload }) as
    { ok: boolean; saved?: boolean; message?: string } | undefined
  if (!reply?.ok) throw new Error(reply?.message || '无法保存付款申请单')
  return reply.saved === true
}
