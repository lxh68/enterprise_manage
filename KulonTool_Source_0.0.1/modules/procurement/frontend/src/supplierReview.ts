export interface SupplierProduct {
  code: string
  available: number | null
  updatedAt: string
}

export interface ReviewSupplier {
  id: string
  name: string
  address: string
  contact: string
  phone: string
  products: SupplierProduct[]
}

export const sampleSuppliers: ReviewSupplier[] = [
  { id: 'SUP-001', name: '启源电气（样例）', address: '杭州市（演练）', contact: '王经理', phone: '',
    products: [
      { code: 'P24092500245', available: 400, updatedAt: '2026-11-18' },
      { code: 'DEMO-P001', available: null, updatedAt: '' },
      { code: 'DEMO-P003', available: null, updatedAt: '' },
      { code: 'DEMO-P005', available: null, updatedAt: '' },
    ] },
  { id: 'SUP-002', name: '丰华电子（样例）', address: '宁波市（演练）', contact: '李经理', phone: '',
    products: [
      { code: 'P24092500245', available: 150, updatedAt: '2026-11-18' },
      { code: 'DEMO-P002', available: null, updatedAt: '' },
      { code: 'DEMO-P003', available: null, updatedAt: '' },
    ] },
]
