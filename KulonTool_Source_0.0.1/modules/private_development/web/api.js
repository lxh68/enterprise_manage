/* Credentials and owner scope are exclusively managed by the Python host. */
globalThis.PrivateAPI = {
  async call(action, data = {}) {
    if (!globalThis.tkwry?.invoke) throw new Error('内嵌连接尚未就绪，请点击重试。');
    const readOnly = new Set(['bootstrap','customers','research','job','config','catalog','prompt_template']);
    // busy means the server rejected the call without executing it, so retrying is safe.
    const busyRetry = new Set(['job','research','bootstrap','customers','analyze','draft']);
    for (let attempt=0;;attempt++) {
      try {
        const response = await globalThis.tkwry.invoke('private_rpc', {payload: {action, data}});
        if (!response?.ok) {
          if (attempt < 3 && response?.error?.code === 'busy' && busyRetry.has(action)) {
            await new Promise(resolve=>setTimeout(resolve,1000*(attempt+1)));
            continue;
          }
          throw new Error(response?.error?.message || '操作未完成，请重试。');
        }
        return response.result;
      } catch(error) {
        // Pinned tkwry may update its navigation epoch on initial load.
        // Never retry a mutation, authentication failure or arbitrary network error.
        if (!readOnly.has(action) || attempt>=3 || error?.name!=='RpcCancelledError'
            || error?.message!=='rpc cancelled by navigation') throw error;
        await new Promise(resolve=>setTimeout(resolve,150*(attempt+1)));
      }
    }
  }
};
