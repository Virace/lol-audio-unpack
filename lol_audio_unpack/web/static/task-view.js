import { esc } from './common.js'
import './task-view.css'
import { settings } from './preferences.js'

export const statuses = {running:'处理中', cancelling:'正在取消', ok:'已完成', partial:'部分完成',
  cancelled:'已取消', failed:'失败', skipped:'已跳过'}
export const active = task => ['running', 'cancelling'].includes(task?.status)
export const canSaveOne = task => task?.status === 'running' && task.kind === 'batch' && !task.side_busy && !task.disconnected

export function confirmAction(title, body, accept, back = '返回') {
  // 独立对话框保留原来的设置和任务详情，进度刷新不会吞掉确认操作。
  const dialog = document.createElement('dialog')
  dialog.className = 'batch-results confirm-action'
  dialog.setAttribute('aria-label', title)
  dialog.innerHTML = `<form method="dialog">
    <header class="modal-hd"><b>${esc(title)}</b></header>
    <div class="modal-body">${body}</div>
    <footer class="modal-ft">
      <button class="btn btn-sec" value="back" autofocus>${esc(back)}</button>
      <button class="btn btn-primary" value="yes">${esc(accept)}</button>
    </footer></form>`
  document.body.append(dialog)
  return new Promise(resolve => {
    dialog.onclose = () => {
      dialog.remove()
      resolve(dialog.returnValue === 'yes')
    }
    dialog.showModal()
  })
}

const actions = { archive:'正在入库', export:'正在导出', audit:'正在检查' }
function duration(seconds) {
  const mm = Math.floor(seconds / 60)
  return mm + ':' + String(seconds % 60).padStart(2,'0')
}

export function taskTitle(task) {
  if (task.disconnected) return '连接中断，进度待确认'
  if (task.status === 'cancelling') return '正在取消…'
  return actions[task.action] || '处理中'
}

// 总进度永远按界面对象或清单条数计，媒体计数只出现在当前处理项。
export function renderProgress(host, task, inspect, cancel) {
  host.hidden = !active(task)
  if (host.hidden) return
  if (host.dataset.job !== task.id) {
    host.dataset.job = task.id
    host.classList.add('live-task')
    host.innerHTML = `<div class="run-main">
        <strong></strong><span class="run-count"></span>
        <button type="button" class="btn btn-ghost btn-xs" data-stop>取消</button>
      </div>
      <progress aria-label="任务总进度"></progress>
      <div class="run-now"><span></span><time></time></div>`
    if (inspect) {
      const details = document.createElement('button')
      details.className = 'run-details'
      details.type = 'button'
      details.setAttribute('aria-label', '查看任务记录')
      details.onclick = inspect
      host.prepend(details)
    }
    host.querySelector('[data-stop]').onclick = cancel
  }
  const {total,completed,unit,object_name,mode} = task.overall || {}
  const p = task.progress || {}
  const bar = host.querySelector('progress')
  host.querySelector('strong').textContent = taskTitle(task)
  host.querySelector('.run-count').textContent = total ? `${completed} / ${total} ${unit}` : '准备中'
  if (total) {
    bar.max = total
    bar.value = completed
    bar.setAttribute('aria-valuetext', `已处理 ${completed} / ${total} ${unit}`)
  } else bar.removeAttribute('value')
  const stop = host.querySelector('[data-stop]')
  stop.hidden = !cancel || task.status !== 'running' || !!task.disconnected
  stop.title = '取消任务'
  const now = host.querySelector('.run-now span')
  now.textContent = [object_name || p.target || '正在准备', mode,
    p.phase === 'media' && (p.total || p.merged) ?
      `媒体 ${(p.completed || 0)+(p.merged || 0)+(p.unavailable || 0)}/${p.total+(p.merged || 0)}` : ''].filter(Boolean).join(' · ')
  now.title = now.textContent
  host.querySelector('time').textContent = duration(task.elapsed || 0)
}

const pop = document.createElement('aside')
pop.id = 'global-task'
pop.setAttribute('aria-label', '当前任务')
pop.hidden = true
document.body.append(pop)
export function globalProgress(task, batch, inspect, cancel) {
  renderProgress(pop, batch ? null : task, inspect, cancel)
}

export function copyWarning(options) {
  const effects = []
  if (options.include_version) effects.push('每个游戏版本分开保存。音频未变化时，也可能再占用一份空间。')
  if (options.group_event) effects.push('一条声音关联多个事件时，各事件目录会分别保存。')
  else if (options.separate) effects.push('相同原件按来源分别保存，会产生多份文件。')
  return effects.map(text=>`<div class="copy-hint">${text}</div>`).join('')
}

export function organizedOptions(organized, include_version, values) {
  return {
    organized, include_version, ignore_revision: settings.ignore_revision,
    group_type: organized && values.group_type,
    group_event: organized && values.group_event,
  }
}

export function objectRows(rows) {
  const groups = new Map()
  rows.forEach((row, index) => {
    const key = row.object_id || row.target
    if (!groups.has(key)) groups.set(key,{name:row.object_name || row.target, entries:[], positions:0})
    const group = groups.get(key)
    group.entries.push({row,index})
    group.positions += row.positions || 0
  })
  for (const group of groups.values()) {
    const states = new Set(group.entries.map(e => e.row.status))
    if (states.size > 1) states.delete('skipped')
    group.status = states.has('cancelled') ? 'cancelled' : states.size > 1 ? 'partial' : [...states][0]
  }
  return [...groups.values()]
}
