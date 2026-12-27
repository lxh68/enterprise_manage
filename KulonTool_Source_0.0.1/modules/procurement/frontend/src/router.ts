import { createRouter, createMemoryHistory } from 'vue-router'
import type { PageId } from './api'

export const pages: { id: PageId; title: string }[] = [
  { id: 'demands', title: '采购需求' },
  { id: 'summary', title: '采购需求汇总' },
  { id: 'supplier-lists', title: '采购订单' },
  { id: 'suppliers', title: '供应商管理' },
  { id: 'payments', title: '付款清单' },
  { id: 'receipts', title: '交付登记' },
  { id: 'orders', title: '销售订单进度' },
]

export const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { path: '/', redirect: '/demands' },
    { path: '/demands', component: () => import('./views/DemandView.vue') },
    { path: '/suppliers', component: () => import('./views/SupplierReviewView.vue') },
    { path: '/supplier-lists', component: () => import('./views/PurchaseOrdersView.vue') },
    { path: '/orders', redirect: '/demands' },
    { path: '/receipts', redirect: '/supplier-lists' },
    ...pages.filter(page => ['payments', 'summary'].includes(page.id)).map(page => ({
      path: `/${page.id}`,
      component: () => import('./views/WorkflowReviewView.vue'),
      props: { page: page.id, title: page.title },
    })),
    { path: '/:pathMatch(.*)*', redirect: '/demands' },
  ],
})
