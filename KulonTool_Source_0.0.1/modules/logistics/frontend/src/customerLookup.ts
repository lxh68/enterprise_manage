import type { InjectionKey } from 'vue'
import { call } from './api'
import type { CustomerReference } from './quotation'

const cacheLifetime = 2 * 60 * 1000
const cacheCapacity = 24

interface CustomerPage {
  items: CustomerReference[]
  next_offset: number | null
}

export function createCustomerLookup() {
  const cache = new Map<string, { results: CustomerPage; expiresAt: number }>()
  const pending = new Map<string, Promise<CustomerPage>>()

  function cached(query: string) {
    const entry = cache.get(query)
    if (entry && entry.expiresAt > Date.now()) return entry.results
    cache.delete(query)
  }

  function load(query: string) {
    const results = cached(query)
    if (results) return Promise.resolve(results)
    return requestPage(query)
  }

  function requestPage(query: string, previous?: CustomerPage) {
    const offset = previous?.next_offset ?? 0
    const key = JSON.stringify([query, offset])
    const existing = pending.get(key)
    if (existing) return existing

    const request = call<CustomerPage>('customer.lookup', { query, offset }).then(page => {
      const results = previous
        ? { items: [...previous.items, ...page.items], next_offset: page.next_offset }
        : page
      if (cache.size >= cacheCapacity && !cache.has(query)) {
        const oldest = cache.keys().next()
        if (!oldest.done) cache.delete(oldest.value)
      }
      cache.set(query, { results, expiresAt: Date.now() + cacheLifetime })
      return results
    }).finally(() => pending.delete(key))
    pending.set(key, request)
    return request
  }

  return { cached, load, requestPage }
}

export const customerLookupKey: InjectionKey<ReturnType<typeof createCustomerLookup>> = Symbol('customerLookup')
