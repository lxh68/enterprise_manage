/* Credentials and owner scope are exclusively managed by the Python host. */
globalThis.MarketingAPI = {
  async call(action, data = {}) {
    if (!globalThis.tkwry?.invoke) throw new Error('内嵌连接尚未就绪，请点击重试。');
    const readOnly = new Set(['bootstrap','refresh','plan','resumable','job','auto_status','prompt_template']);
    // A transport "busy" answer is produced before the operation runs, so a
    // backed-off retry can never duplicate work: 2s / 4s / 8s, then surface it.
    const busyWait = [2000, 4000, 8000];
    let busyRetries = 0, navRetries = 0;
    for (;;) {
      try {
        const response = await globalThis.tkwry.invoke('marketing_rpc', {payload: {action, data}});
        if (!response?.ok) throw new Error(response?.error?.message || '操作未完成，请重试。');
        return response.result;
      } catch(error) {
        const message = error?.message || '';
        if (/服务忙|Service busy/.test(message) && busyRetries < busyWait.length) {
          await new Promise(resolve=>setTimeout(resolve, busyWait[busyRetries++]));
          continue;
        }
        // Pinned tkwry may update its navigation epoch on initial load.
        // Never retry a mutation, authentication failure or arbitrary network error.
        if (!readOnly.has(action) || navRetries>=3 || error?.name!=='RpcCancelledError'
            || error?.message!=='rpc cancelled by navigation') throw error;
        navRetries++;
        await new Promise(resolve=>setTimeout(resolve,150*navRetries));
      }
    }
  }
};
