import {copyNumber, esc} from './common.js'
import {active, statuses, confirmAction, renderProgress} from './task-view.js'
import {mountReport, resultInfo} from './task-report.js'
import { versionLabel } from './preferences.js';
import './task-history.css'

const content = {all:'全部', VO:'语音', SFX:'音效', MUS:'音乐', category:'仅选人'}
const formats = {wav:'WAV',wem:'原始文件',both:'原件和 WAV'}
const phase = {submitted:'已提交', start:'开始处理', done:'来源处理结束', cancelling:'已请求取消', finished:'任务结束'}
const date = value => value?.slice(0,19).replace('T',' ') || ''
const text = parts => parts.filter(Boolean).map(esc).join(' · ')
const badge = status => `<span class="badge ${status === 'ok' ? 'b-ok' : status === 'failed' ? 'b-err' : 'b-CTRL'}">${esc(statuses[status])}</span>`

function optionsFor(record) {
  const o = record.options
  const audio = record.kind === 'batch' && record.action !== 'audit' ?
    [content[o.filter || 'all'], o.lobby && o.category!=='Lobby' && '含选人音频', o.unique_only && '仅独有'] : []
  const layout = record.action==='export' ?
    [formats[o.format], o.format!=='wem' && o.sample_format?.toUpperCase(), o.save_as ? '另存为' : '默认目录',
      o.organized ? '保留目录结构' : '平铺', o.include_version && '带版本号', o.group_type && '按类型',
      o.group_event && '按事件', o.separate && !o.group_event && '按来源', o.hardlink && '原件硬链接', o.filename] : []
  return [text([versionLabel(o.version),o.locale,...audio]),text(layout)].filter(Boolean).map(line=>`<div>${line}</div>`).join('')
}

function scopeRows(record, names) {
  const {targets,items,options} = record
  if (!targets.length) return items.map(({id,source,scope,preferred,title})=>{
    const key = scope.champion ?? 'map:'+scope.map
    const kind = title || scope.category==='Lobby' ? '大厅' : scope.skin_ids?.map(n=>n===0?'原皮':'#'+n).join('、')
    const label = names.get(key) || scope.champion || '地图 '+scope.map
    return [text([label, kind, title || 'ID '+id]), text([preferred, source?.split(/[\\/]/).pop()])]
  })
  const groups = new Map()
  for (const t of targets) {
    const key = t.object || t.id
    if (!groups.has(key)) groups.set(key,[esc(t.name || names.get(t.id) || t.id),[]])
    const skins = t.id.startsWith('map:') || options.category==='Lobby' ? '' :
      t.skins?.length ? t.skins.map(n=>n===0?'原皮':'#'+n).join('、') : '全部皮肤'
    const detail = text([t.mode, t.id, skins, t.failed_count && t.failed_count+' 个失败项'])
    groups.get(key)[1].push(detail)
  }
  return [...groups.values()].map(([name,parts])=>[name,parts.join('<br>')])
}

function selections(box, record, names) {
  const rows = scopeRows(record,names)
  const unit = record.targets.length ? ' 个对象' : ' 条声音'
  box.innerHTML = `<div class="record-line"><b>${record.retry_failed ? '重试范围' : '当时选择'}</b>
    <span>${rows.length}${unit}</span></div>
    <div class="record-scopes"></div><button class="btn btn-ghost btn-xs" hidden>显示更多</button>`
  const more = box.querySelector('button')
  let offset=0
  function append() {
    const page=rows.slice(offset,offset+40)
    box.querySelector('.record-scopes').insertAdjacentHTML('beforeend', page.map(([name,extra])=>
      `<div><strong>${name}</strong><small>${extra}</small></div>`).join(''))
    offset+=page.length
    more.hidden=offset>=rows.length
  }
  more.onclick=append
  append()
}

// 明细和过程只对当前任务有效，切换任务后仍保留当时的范围、计数和可重跑的选择。
function renderDetail(host,r,ctx,names) {
  const task = ctx.task?.id===r.task_id ? ctx.task : null
  const result = task?.result
  const retry = task && ['cancelled','failed','partial'].includes(r.status)
  const issue = result?.history_error || task?.history_error || task?.error || result?.error
  const overall = r.overall
  const stats = resultInfo(r.totals || {})
  const duration = r.elapsed ? '耗时 '+r.elapsed+' 秒' : '耗时不足 1 秒'
  const progress = !active(r) && overall?.total ? `已处理 ${overall.completed} / ${overall.total} ${esc(overall.unit)}` : ''
  host.innerHTML = `<div class="record-heading">
    <div class="record-line"><strong>${esc(r.label)}</strong>${badge(r.status)}</div>
    <div class="record-meta">${text([date(r.at),!active(r) && r.elapsed != null && duration,r.retry_of && '重试'])}</div>
    <div class="record-options">${optionsFor(r)}</div>
    ${issue ? `<div class="batch-error">${esc(issue)}</div>` : ''}
    <div class="record-number"></div>
    <div class="record-actions">
      ${r.repeatable ? '<button class="btn btn-primary btn-sm" data-record-write="repeat">重新执行</button>' : ''}
      ${task?.retryable ? '<button class="btn btn-sec btn-sm" data-record-write="retryFailed">仅重试失败项</button>' : ''}
      ${retry ? '<button class="btn btn-sec btn-sm" data-record-write="retry">按原范围重试</button>' : ''}
      ${result?.output ? '<button class="btn btn-sec btn-sm" data-folder>打开所在文件夹</button>' : ''}
      ${r.action==='archive' ? '<button class="btn btn-sec btn-sm" data-library>查看媒体库</button>' : ''}
    </div>
    <div class="batch-error" role="alert" data-action-error></div>
  </div>
  ${progress || stats ? `<div class="record-totals">${progress}${stats}</div>` : ''}
  <section data-scope></section>
  <section data-report></section>
  ${task ? '<details class="record-log"><summary>本次过程</summary><div></div></details>' : ''}`
  if ((issue || ['partial','failed'].includes(r.status)) && task?.request_id) {
    const box = host.querySelector('.record-number')
    box.textContent='排错编号 '+task.request_id+' '
    copyNumber(box,task.request_id)
  }
  selections(host.querySelector('[data-scope]'),r,names)
  if (result?.targets?.length) mountReport(host.querySelector('[data-report]'),task,ctx)
  const log=host.querySelector('.record-log')
  if (log) log.ontoggle=async()=>{
    if (!log.open) return
    const box=log.querySelector('div')
    try {
      const rows=await ctx.api('log',{id:task.id})
      box.innerHTML=rows.map(row=>`<div>${text([row.at.slice(11,19),row.target,phase[row.phase],statuses[row.status],row.error])}</div>`).join('')
    } catch(err) { box.textContent=err.message }
  }
  const actionError=host.querySelector('[data-action-error]')
  host.querySelectorAll('[data-record-write]').forEach(button=>{
    button.onclick=async()=>{
      if (ctx.blocked()) return
      actionError.replaceChildren()
      try { await ctx[button.dataset.recordWrite](r) }
      catch(err) {
        actionError.textContent=err.message
        if (err.requestId) copyNumber(actionError,err.requestId)
      }
    }
  })
  const folder = host.querySelector('[data-folder]')
  if (folder) folder.onclick=()=>ctx.openFolder(result.folder || result.output)
  const library = host.querySelector('[data-library]')
  if (library) library.onclick=ctx.showLibrary
  host.scrollTop=0
}

export function mountHistory(view,ctx,back) {
  const names = new Map(ctx.source?.entries.map(e=>[e.id,e.name]))
  const panel=document.createElement('div')
  panel.className='history-panel'
  panel.innerHTML=`<section class="col col-mid">
    <div class="right-hd"><b>最近任务</b><button class="btn btn-ghost btn-xs" data-clear hidden>清空记录</button></div>
    <div class="record-list" aria-label="任务记录"></div>
    </section>
    <section class="col col-right">
      <div class="right-hd"><b>任务详情</b>
        ${ctx.source ? '<button class="btn btn-sec btn-xs" data-back>← 返回选择对象</button>' : ''}
      </div>
      <div id="record-progress" hidden></div>
      <div class="right-scroll record-detail"></div>
    </section>`
  view.append(panel)
  view.classList.add('show-records')
  const list=panel.querySelector('.record-list')
  const detail=panel.querySelector('.record-detail')
  const clear=panel.querySelector('[data-clear]')
  const bar=panel.querySelector('#record-progress')
  const goBack=panel.querySelector('[data-back]')
  if (goBack) goBack.onclick=back
  let selected, lastTask, lastStatus, listRequest=0, detailRequest=0

  function sync() {
    clear.disabled=ctx.blocked()
    for (const button of panel.querySelectorAll('[data-record-write]')) {
      button.disabled=ctx.blocked()
      button.title=button.disabled ? '请等待当前任务结束' : ''
    }
  }
  async function select(record) {
    const request=++detailRequest
    if (selected!==record.task_id) detail.textContent='正在读取任务详情…'
    selected=record.task_id
    for (const button of list.children) {
      button.setAttribute('aria-pressed',String(button.dataset.key===selected))
    }
    try {
      const data = await ctx.api('task-detail',record.id ? {id:record.id} : {task_id:selected})
      if (!panel.isConnected || request!==detailRequest) return
      renderDetail(detail,data,ctx,names)
      sync()
    } catch(err) {
      if (request===detailRequest) detail.textContent=err.message
    }
  }
  async function refresh() {
    const request=++listRequest
    try {
      const rows=await ctx.api('exports')
      if (!panel.isConnected || request!==listRequest) return
      const task=ctx.task
      clear.hidden=!rows.length
      // 主任务落库和发布终态可能相差一个轮询周期，同一编号始终只列一次。
      if (task && !task.record_id && !rows.some(row=>row.task_id===task.id)) {
        rows.unshift({task_id:task.id,label:task.label,status:task.status,at:task.at})
      }
      list.replaceChildren()
      if (!rows.length) {
        ++detailRequest
        selected=null
        list.innerHTML='<p class="empty">暂无任务记录</p>'
        detail.innerHTML='<p class="empty">任务完成后可在这里查看选择和结果。</p>'
        return
      }
      for (const row of rows) {
        const btn=document.createElement('button')
        btn.className='record-entry'
        btn.dataset.key=row.task_id
        btn.innerHTML=`<div class="record-line"><strong>${esc(row.label)}</strong>${badge(row.status)}</div>
          ${row.sources ? `<span>${esc(versionLabel(row.sources))}</span>` : ''}
          <time>${esc(date(row.at))}</time>`
        btn.onclick=()=>select(row)
        list.append(btn)
      }
      await select(rows.find(r=>r.task_id===selected) || rows[0])
    } catch(err) {
      if (request===listRequest) list.textContent=err.message
    }
  }
  clear.onclick=async()=>{
    if (!await confirmAction('清空任务记录？','清除历史选择和重新执行入口，保留媒体库、导出文件与诊断日志。','清空记录')) return
    if (ctx.blocked()) return
    try {
      await ctx.api('clear-exports')
      ctx.recordsChanged()
      await refresh()
    } catch(err) { ctx.toast(err.message) }
  }
  function update(task) {
    renderProgress(bar,task,null,ctx.cancel)
    sync()
    if (lastTask!==task?.id || lastStatus!==task?.status) {
      if (task && lastTask!==task.id && active(task)) selected=task.id
      lastTask=task?.id
      lastStatus=task?.status
      void refresh()
    }
  }
  lastStatus='init'
  return {update,refresh,destroy(){
    ++detailRequest
    ++listRequest
    panel.remove()
    view.classList.remove('show-records')
  }}
}
