// 缓存每个模式的音乐皮肤。勾选、切换类型或调整皮肤时只需重新取交集。
export function batchMusic(api, scope, changed) {
  const rows = new Map()
  let request, controller

  function stop() {
    controller?.abort()
    controller = request = undefined
  }

  function retry() {
    stop()
    for (const [id, row] of rows) if (row.error) rows.delete(id)
  }

  function check(groups) {
    const next = JSON.stringify(groups)
    if (next === request) return
    stop()
    request = next
    const pending = groups.map(ids => ids.filter(id => !rows.has(id))).filter(ids => ids.length)
    if (!pending.length) return
    controller = new AbortController()
    scan(pending, controller.signal)
  }

  // 按英雄分批，同一头像下的普通和经典来源一起返回。
  async function scan(pending, signal) {
    for (let i = 0; i < pending.length; i += 10) {
      if (signal.aborted) return
      const ids = pending.slice(i, i + 10).flat()
      try {
        const targets = ids.map(id => ({id}))
        const result = await api('batch-music', {scope, targets}, signal)
        if (signal.aborted) return
        for (const id of ids) {
          const row = result[id]
          rows.set(id, row?.error || Array.isArray(row?.skins) ? row : {error:'未返回音乐查找结果'})
        }
      } catch (error) {
        if (signal.aborted) return
        for (const id of pending.slice(i).flat()) rows.set(id, {error:error.message})
        changed()
        return
      }
      changed()
    }
  }

  return {check, get: id => rows.get(id), stop, retry}
}
