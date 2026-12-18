import { versionLabel } from './preferences.js'
import { $, api, esc, problem, toast } from './common.js'
import { updateTask, batchFinished, refreshHistory } from './batch.js'
import { active, canSaveOne, confirmAction, copyWarning, globalProgress, statuses } from './task-view.js'

export function taskController(ctx, inBatch) {
  let timer, menuAction, generation = 0, pending = false, saving = false, checking = false
  // 只在发起页响应本次提交。其他页会收到进度，刷新后的页面也会恢复任务。
  let ownTask, ownSubmission
  const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('lau-tasks') : null
  const blocked = () => pending || checking || saving || active(ctx.task) || !!ctx.task?.side_busy || !!ctx.task?.disconnected
  const allowed = count => !blocked() || (count === 1 && !pending && !checking && !saving && canSaveOne(ctx.task))

  function syncExport() {
    // 另一窗口也可能开始或结束任务，已展开的菜单不继续提供旧操作。
    const action = !allowed(1) ? 'wait' : canSaveOne(ctx.task) ? 'save-as' : 'export'
    if (menuAction !== action && $('track-menu').matches(':popover-open')) $('track-menu').hidePopover()
    menuAction = action
    for (const el of document.querySelectorAll('#actions [data-export-count],#favorite-export[data-export-count]')) {
      const count = Number(el.dataset.exportCount)
      el.disabled = !count || !allowed(count)
      if (!el.dataset.normalLabel) el.dataset.normalLabel = el.textContent.trim()
      const label = count === 1 && canSaveOne(ctx.task) ? '单条另存为…' : el.dataset.normalLabel
      if (el.textContent.trim() !== label) el.textContent = label
      el.title = !count || !blocked() ? '' : el.disabled ? '请等待当前任务结束' : '批量处理期间可单条另存到其他目录'
    }
    for (const el of document.querySelectorAll('#source,#output,[data-pick="output"],#load')) {
      if (blocked() && !el.disabled) {
        el.disabled = true
        el.dataset.lockedByTask = 'true'
        el.title = '请等待当前任务结束'
      } else if (!blocked() && el.dataset.lockedByTask) {
        delete el.dataset.lockedByTask
        el.disabled = false
        el.title = ''
      }
    }
    ctx.syncDialog?.()
  }

  function render() {
    const task = ctx.task
    if (inBatch()) updateTask(task)
    globalProgress(task, inBatch(), ctx.history, ctx.cancel)
    syncExport()
  }

  function openResult(result) {
    return ctx.openFolder(result.folder || result.output, result.reveal_file)
  }

  function revealExport(result) {
    if (ctx.settings.open_after_export && result?.action === 'export' && result.folder) void openResult(result)
  }

  function showTask(task, announce = true, submitted = false) {
    clearTimeout(timer)
    const old = ctx.task
    ctx.task = task
    render()
    if (active(task) || task?.side_busy) timer = setTimeout(poll,task.disconnected ? 2000 : 450)
    if (task && !active(task) && (task.id === ownTask || (ownSubmission && task.submission === ownSubmission))) {
      ownTask = ownSubmission = null
      if (task.status === 'ok') revealExport(task.result)
    }
    if (!announce || (!submitted && !active(old))) return
    if (!task) {
      toast('本机服务已重启，无法确认上次任务结果，请核对导出目录')
    } else if (!active(task) && (submitted || task.id === old?.id)) {
      const result = task.result
      const historyError = result?.history_error || task.history_error
      if (['archive','export'].includes(result?.action)) window.dispatchEvent(new Event('library-changed'))
      if (task.status === 'cancelled' && !historyError) return
      const failed = task.status === 'failed' || task.status === 'partial'
      const message = historyError ? historyError + ' · 编号 ' + task.request_id :
        failed ? statuses[task.status] + '，请查看批量处理中的任务记录' :
        result?.output ? '导出完成' : task.label + ' · ' + statuses[task.status]
      const open = result?.output && task.status === 'ok' ? ()=>openResult(result) : null
      if (inBatch()) batchFinished(message,open)
      else toast(message,open)
    }
  }

  async function poll() {
    if (pending) return
    const request = ++generation
    try {
      const next = await api('task')
      if (request === generation) {
        checking = false
        showTask(next)
      }
    } catch {
      if (request !== generation) return
      if (active(ctx.task) || ctx.task?.side_busy) showTask({...ctx.task, disconnected:true})
      else timer = setTimeout(poll,2000)
    }
  }

  async function submit(route, data) {
    if (pending || checking) throw new Error('正在确认上次提交，请稍候')
    if (route !== 'cancel' && blocked()) throw new Error('请等待当前任务结束')
    pending = true
    if (route !== 'cancel') {
      ownTask = null
      ownSubmission = data.submission
    }
    clearTimeout(timer)
    ++generation
    render()
    let result
    try {
      result = await api(route,data)
    } catch (error) {
      // 未收到提交回包时先取回当前状态，不自动再发一次写入。
      pending = false
      checking = true
      await poll()
      if (checking) render()
      if (error.status === 0 && data.submission && ctx.task?.submission === data.submission) {
        channel?.postMessage('refresh')
        return ctx.task
      }
      throw error
    }
    pending = false
    if (route !== 'cancel') ownTask = result.id
    showTask(result,true,route!=='cancel')
    channel?.postMessage('refresh')
    return result
  }

  async function cancel() {
    const task = ctx.task
    if (task?.status !== 'running' || pending || task.disconnected) return
    const message = task.action === 'audit' ? '将停止后续检查。' : '将停止后续处理。已保存的原件和导出文件会保留。'
    const yes = await confirmAction('确认取消任务？',`<b>${esc(task.label)}</b><p>${message}</p>`, '确认取消','继续处理')
    if (!yes || ctx.task?.id !== task.id || ctx.task.status !== 'running') return
    try { await submit('cancel',{id:task.id}) }
    catch (err) { problem(err) }
  }

  async function start(payload) {
    // 大型离线选择只传一次重复的范围、文件路径和事件，避免重复文本撑满请求。
    if (payload.kind==='selection' && payload.items?.length>1000 && payload.items.every(item=>item.scope.library)) {
      const groups = new Map()
      for (const {scope,source,stamp,id,preferred} of payload.items) {
        const key = JSON.stringify([scope,source,stamp])
        if (!groups.has(key)) groups.set(key,{scope,source,stamp,numbers:[],events:new Map()})
        const {numbers,events} = groups.get(key)
        if (!events.has(preferred)) events.set(preferred,events.size)
        numbers.push([id,events.get(preferred)])
      }
      const library_groups = [...groups.values()].map(({scope,source,stamp,numbers,events})=>{
        const group = [scope,source,numbers,[...events.keys()]]
        // 由客户端直接收藏的记录保留入库前的查询凭据。
        if (stamp!==scope.library) group.push(stamp)
        return group
      })
      payload = {...payload,items:undefined,library_groups}
    }
    return submit('start',{...payload, submission:crypto.randomUUID()})
  }
  async function retry(route,record) {
    if (ctx.task?.id !== record.task_id) throw new Error('当前任务已变化，请重新选择任务记录')
    return submit(route,{id:record.task_id})
  }
  async function independent(payload, taskId) {
    if (!allowed(1) || ctx.task?.id !== taskId || !canSaveOne(ctx.task)) throw new Error('当前任务已变化，请重新打开导出窗口')
    saving = true
    render()
    try {
      const result = await api('save-single',{...payload, alongside:taskId, submission:crypto.randomUUID()})
      window.dispatchEvent(new Event('library-changed'))
      if (result.status !== 'ok') {
        const row = result.targets?.[0]
        const reason = row?.error || row?.export_errors?.[0]?.error || '请查看导出目录'
        throw new Error((result.status === 'partial'?'部分完成，':'单条另存失败，') + reason + (result.request_id?' · 编号 '+result.request_id:''))
      }
      revealExport(result)
      toast(result.history_error || '单条另存完成',()=>openResult(result))
    } finally {
      saving = false
      render()
      channel?.postMessage('refresh')
      channel?.postMessage('records')
      refreshHistory()
      void poll()
    }
  }

  async function repeat(r) {
    if (blocked() || !r.repeatable) return
    const output = r.save_as ? await ctx.pick('directory') : ctx.settings.output
    if (!output) return
    const body=`<b>${esc(r.label)}</b><p>${esc(versionLabel(r.sources))}</p>
      <p>按记录的 ${r.count} 个声音位置重新导出。缺少的原件将单独报告。</p>
      ${copyWarning(r)}
      ${r.hardlink ? '<p>原件使用硬链接，原地编辑会改动媒体库原件。</p>' : ''}
      ${r.omitted ? `<p>原任务另有 ${r.omitted} 个来源未能取得，本次只处理已记录的部分。</p>` : ''}
      <div class="mono">${esc(output)}</div>`
    if (!await confirmAction('重新执行导出？',body,'开始导出')) return
    return submit('repeat',{id:r.id,output,submission:crypto.randomUUID()})
  }

  if (channel) channel.onmessage = event => {
    if (event.data === 'records') refreshHistory()
    else void poll()
  }
  window.addEventListener('focus',poll)
  window.addEventListener('export-selection',syncExport)
  document.addEventListener('visibilitychange',()=>{ if (!document.hidden) void poll() })
  Object.assign(ctx,{start,blocked,cancel,syncExport,repeat,independent,allowed,
    recordsChanged:()=>channel?.postMessage('records'),
    retryFailed:r=>retry('retry-failed',r),retry:r=>retry('retry',r)})
  return {render,showTask,poll}
}
