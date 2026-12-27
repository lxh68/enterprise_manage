import { createMemoryHistory, createRouter } from 'vue-router'

const views = {
  quotation: () => import('./views/QuotationView.vue'),
  shipment: () => import('./views/ShipmentView.vue'),
  receiving: () => import('./ReceivingRegister.vue'),
  documents: () => import('./views/DocumentsView.vue'),
  tracking: () => import('./views/TrackingView.vue'),
  expenses: () => import('./views/ExpensesView.vue'),
  statistics: () => import('./views/StatisticsView.vue'),
} as const

export type PageId = keyof typeof views
export const router = createRouter({
  history: createMemoryHistory(),
  routes: Object.entries(views).map(([page, component]) => ({ path: '/' + page, name: page, component })),
})
