import type { PageId } from './router'

export interface ModuleInfo {
  actor: string
  page: PageId
  schema_version: number
}

async function invoke<T>(payload: { action: string; body?: object }): Promise<T> {
  if (!window.tkwry) throw new Error('请从 KULON TOOL 工作台打开物流页面')
  const reply = await window.tkwry.invoke('logistics_rpc', { payload }) as {
    ok: boolean; result?: T; message?: string
  }
  if (!reply?.ok || reply.result === undefined) throw new Error(reply?.message || '物流服务请求失败')
  return reply.result
}

export async function getModuleInfo(): Promise<ModuleInfo> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await invoke<ModuleInfo>({ action: 'info' })
    } catch (error) {
      if (attempt >= 3 || !/rpc cancelled by navigation/i.test(String(error))) throw error
      await new Promise(resolve => setTimeout(resolve, 150 * (attempt + 1)))
    }
  }
}

export function call<T>(action: string, body: object = {}) {
  return invoke<T>({ action, body })
}
