export const methods = {company_arranged:'我方安排运输', customer_pickup:'客户自提'}
export const methodLabels = {...methods, pending:'待确认'}
export const legacyLabels:Record<string,string> = {forwarder:'物流专员叫货代提货', customer_pickup:'客户叫货代提货', warehouse:'杭州仓库直发', supplier:'供应商直发'}
export const states = {transit:'运输中', transfer:'中转仓签收', customer_signed:'客户签收', recipient_signed:'指定收件人签收', exception:'运输异常'}
export function deliveryStatusLabel(status:string) {
  return status === '部分收货' ? '部分运单已签收' : status
}
type Method = keyof typeof methods
type Origin = 'warehouse'|'supplier'
export type Status = keyof typeof states
export interface Row {order_no:string; customer:string; status:string; stage:null|'planned'|'handed'; method?:keyof typeof methodLabels}
interface Event {id:number; status:Status; note:string; recipient:string; actor:string; created_at:string}
export interface Bill {id:string; number:string; status:Status; revision:number; history:Event[]}
export interface Plan {method:Method; origin:Origin; location:string; carrier:string; version_id:string|null; cargo_note:string; expected_at:string}
export interface Detail {
  freight_inquiry:{number:string;status:string}|null; freight_cost:string|null; currency:string|null; destination:string
  order:string; customer:string; linked_quote:{number:string;version:number;until:string;transport?:string}|null
  shipment:(Omit<Plan,'method'> & {method:keyof typeof methodLabels; legacy_method:string|null; stage:string; revision:number; planned_at:string; handed_at:string; contact:string; handed_by:string})|null
  cargo_confirmation?:{id:string; origin:Origin; location:string; confirmed_at:string; confirmed_by:string; status:string; error:string}|null
  lines:{id:string; model:string; quantity:number; warehouse:number; supplier:number; supplier_available:number}[]
  quotes:{id:string; label:string; destination:string; until:string; provider:string; cost:string|null; currency:string|null}[]
  files:{id:string; kind:'photo'|'document'; filename:string; mime:string}[]
  bills:Bill[]; direct_numbers:string[]
}
