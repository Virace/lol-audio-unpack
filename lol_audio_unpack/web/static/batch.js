import {esc, avatar, observePortraits} from './common.js'
import {chooseSkin} from './skins.js'
import {initials} from './initials.js'

const actions = {export: '导出音频', audit: '检查事件'}
const statuses = {running: '进行中', cancelling: '正在取消', cancelled: '已取消', partial: '部分完成', failed: '失败', ok: '完成', skipped: '跳过'}
const types = {all: '全部', VO: '语音', SFX: '音效', MUS: '音乐', category: '原始分类', onlyLobby: '仅大厅'}
const samples = {pcm16: 'PCM 16 位', pcm24: 'PCM 24 位', pcm32: 'PCM 32 位', float: '浮点 32 位', auto: '自动'}
const formats = {wav: 'WAV', wem: '原始文件', both: '两种格式'}
const categoryOf = entry => entry.special ? 'special' : entry.group
let state, ctx, view, task

function mountBatch(root, context) {
  ctx = context
  const key = JSON.stringify([ctx.source.scope, ctx.source.builds, ctx.source.entries.map(e => e.id)])
  if (state?.key !== key) {
    state = {
      key, selected: new Map(), preset: '', tab: 'all', search: '', scroll: 0,
      action: 'export', filter: 'all', category: '', advanced: false, settings: {}, lobby: false
    }
    if (ctx.source.entries.every(e => e.special)) state.tab = 'special'
  }
  for (const field of ['output', 'hardlink', 'format', 'sample_format', 'group_type', 'group_event']) {
    if (state.settings[field] !== ctx.settings[field] || state[field] === undefined) {
      state[field] = ctx.settings[field] ?? ''
      state.settings[field] = ctx.settings[field]
    }
  }
  if (!Object.hasOwn(formats, state.format)) state.format = 'wav'
  if (!Object.hasOwn(samples, state.sample_format)) state.sample_format = 'pcm16'
  view = document.createElement('div')
  view.className = 'tri-layout batch'
  root.replaceChildren(view)
  view.innerHTML = `
    <aside class="col col-left">
      <div class="right-hd"><b>选择范围</b></div>
      <div class="roster-scroll">
        <div class="batch-label">快速选择</div>
        <div id="batch-presets"></div>
        <button class="btn btn-sec btn-sm batch-paste" data-b="paste">粘贴多个 ID…</button>
      </div>
    </aside>
    <section class="col col-mid">
      <div class="mid-hero-hd">
        <div class="hero-row">
          <b>选择对象</b>
          <div class="batch-line">
            <input class="input" type="search" aria-label="搜索批量对象" placeholder="搜英雄 / 地图…" data-field="search" value="${esc(state.search)}">
            <button class="btn btn-sec btn-xs" data-b="add">全选当前</button>
            <button class="btn btn-ghost btn-xs" data-b="remove">取消当前</button>
            <button class="btn btn-ghost btn-xs" data-b="preset" data-value="clear">清空全部</button>
          </div>
        </div>
        <div class="filter-bar" id="batch-tabs"></div>
      </div>
      <div class="mid-scroll" id="batch-list"></div>
    </section>
    <aside class="col col-right">
      <div class="right-hd"><b>批量任务</b><span class="batch-hint">${esc(ctx.source.label)}</span></div>
      <div class="right-scroll">
        <div id="batch-options"></div>
        <div id="batch-task" aria-live="polite"></div>
      </div>
    </aside>`
  view.onclick = e => handleClick(e).catch(error => ctx.toast(error.message))
  view.oninput = e => {
    const key = e.target.dataset.field
    if (!key) return
    state[key] = e.target.type === 'checkbox' ? e.target.checked : e.target.value
    if (key === 'search') renderList(true)
    if (key === 'output') $('output-hint').textContent = outputHint()
    if (key === 'hardlink') $('options').querySelector('summary').textContent = advancedLabel()
    if (key === 'output' || key === 'category') syncButton()
  }
  renderList()
  renderOptions()
  updateTask(ctx.task)
}

const $ = id => view.querySelector(`#batch-${id}`)
const busy = () => ['running', 'cancelling'].includes(task?.status)
const chip = (act, value, text, active) => `<button class="fchip ${active ? 'active' : ''}" data-b="${act}" data-value="${esc(value)}">${esc(text)}</button>`

function filtered() {
  const q = state.search.trim().toLowerCase()
  return ctx.source.entries.filter(e =>
    ((state.tab === 'all' && !e.special) || state.tab === categoryOf(e) || (state.tab === 'selected' && state.selected.has(e.id))) &&
    [e.name, e.id, e.title, initials[e.id], e.number].some(s => s != null && String(s).toLowerCase().includes(q)))
}

function renderList(reset = false) {
  const {entries} = ctx.source
  const regular = entries.filter(e => !e.special).length
  const groups = regular ? [['all', '常规', regular]] : []
  for (const [group, name] of [['champion', '英雄'], ['map', '地图'], ['special', '特殊']]) {
    const n = entries.filter(e => categoryOf(e) === group).length
    if (n) groups.push([group, name, n])
  }
  $('presets').innerHTML = groups.map(([id, label, n]) => `
    <button class="roster-item ${state.preset === id ? 'active' : ''}" data-b="preset" data-value="${id}">
      <span>${id === 'all' ? '全部常规对象' : id === 'special' ? '仅特殊对象' : '全部' + label}</span><span class="mono">${n}</span>
    </button>`).join('')
  $('tabs').innerHTML = [...groups, ['selected', '已选', state.selected.size]].map(([id, label, n]) =>
    chip('tab', id, `${label} (${n})`, state.tab === id)).join('')
  const list = $('list')
  list.innerHTML = `<div class="b-card">${filtered().map(entry => {
    const id = esc(entry.id)
    const checked = state.selected.has(entry.id)
    const skins = state.selected.get(entry.id)
    const label = !skins ? '全部皮肤' : skins.length === 1 ?
      (skins[0] === 0 ? '仅原皮肤' : `皮肤 #${skins[0]}`) : `已选 ${skins.length} 款`
    return `<div class="b-row">
      <label>
        <input type="checkbox" data-b="toggle" data-value="${id}" ${checked ? 'checked' : ''}>
        ${avatar(entry, 24)}<b>${esc(entry.name)}</b>
        <span class="batch-hint">${entry.special ? esc(entry.special) + ' · ' : ''}${entry.name === entry.id ? '' : id}${entry.number != null ? ' · ' + esc(entry.number) : ''}</span>
      </label>
      ${entry.group === 'champion' && checked ? `
        <button class="skin-pill-btn" data-b="skins" data-value="${id}" aria-label="${esc(entry.name)} ${label}">${label} ▾</button>` : ''}
    </div>`
  }).join('') || '<div class="batch-label">没有符合条件的对象</div>'}</div>`
  list.scrollTop = reset ? 0 : state.scroll
  list.onscroll = () => {state.scroll = list.scrollTop}
  if (reset) state.scroll = 0
  observePortraits()
  if ($('count')) $('count').textContent = `${state.selected.size} 个对象`
  if ($('lobby')) $('lobby').hidden = !canLobby()
  syncButton()
}

function showSelected() {
  state.tab = 'selected'
  state.search = ''
  state.preset = ''
  view.querySelector('[data-field=search]').value = ''
  renderList(true)
}

function addTarget(id, skins = null) {
  const entry = ctx.source.entries.find(e => e.id === id)
  if (!entry) return ctx.toast('该对象不在当前来源中')
  if (entry.group !== 'champion') skins = null
  const previous = state.selected.get(id)
  if (previous === null || skins === null) state.selected.set(id, null)
  else if (skins.length) state.selected.set(id, [...new Set([...(previous || []), ...skins])].sort((a,b) => a - b))
  showSelected()
}

function pasteTargets() {
  const owner = view
  const dialog = document.createElement('dialog')
  dialog.className = 'batch-skins'
  dialog.innerHTML = `<form method="dialog">
    <div class="modal-hd"><b>按 ID 添加对象</b><button value="close" aria-label="关闭">✕</button></div>
    <div class="modal-body">
      <span class="batch-hint">用空格、逗号或换行分隔。可填英雄编号、内部名、地图编号。编号重复时用 hero:11 或 map:11 区分。</span>
      <textarea class="input mono" rows="4" placeholder="157, Yasuo, map:11" aria-label="批量对象 ID" autofocus></textarea>
      <div data-review class="batch-hint"></div>
    </div>
    <div class="modal-ft"><span class="batch-hint">保留已选皮肤范围</span><button value="apply" class="btn btn-primary" disabled>添加到已选</button></div>
  </form>`
  const input = dialog.querySelector('textarea')
  const review = dialog.querySelector('[data-review]')
  const apply = dialog.querySelector('[value=apply]')
  const found = new Set()
  input.oninput = () => {
    found.clear()
    const problems = []
    const tokens = new Set(input.value.split(/[\s，、,;；]+/).filter(Boolean))
    for (const token of tokens) {
      const [, prefix, raw] = token.match(/^(?:(map|hero|champion):)?(.*)$/i)
      const key = raw.toLowerCase()
      const matches = ctx.source.entries.filter(e => {
        if (prefix && e.group !== (prefix.toLowerCase() === 'map' ? 'map' : 'champion')) return false
        return key === e.id.toLowerCase() || key === String(e.number ?? '') && key !== '' ||
          (e.group === 'map' && key === e.id.slice(4))
      })
      if (matches.length === 1) found.add(matches[0].id)
      else problems.push(`${token}（${matches.length ? '编号有歧义' : '未找到'}）`)
    }
    const entries = ctx.source.entries.filter(e => found.has(e.id))
    review.textContent = `匹配 ${entries.length} 项 · ${entries.map(e => e.name).join('、')}`
    if (problems.length) review.textContent += `\n请修正 ${problems.join('、')}`
    review.classList.toggle('batch-error', !!problems.length)
    apply.disabled = !found.size || !!problems.length
  }
  dialog.onclose = () => {
    dialog.remove()
    if (dialog.returnValue !== 'apply' || apply.disabled || owner !== view) return
    for (const id of found) if (!state.selected.has(id)) state.selected.set(id, null)
    showSelected()
  }
  view.append(dialog)
  dialog.showModal()
}

function confirmTask(payload) {
  const dialog = document.createElement('dialog')
  dialog.className = 'batch-skins'
  const isExport = payload.action === 'export'
  const targets = payload.targets
  dialog.innerHTML = `<form method="dialog">
    <div class="modal-hd"><b>确认${actions[payload.action]}</b><button value="cancel" aria-label="关闭">✕</button></div>
    <div class="modal-body">
      <div><b>${esc(ctx.source.label)}</b></div>
        <div>音频内容 · ${payload.category==='Lobby' ? types.onlyLobby : payload.filter === 'category' ? esc(payload.category) : types[payload.filter]}${payload.lobby && payload.filter !== 'category' ? ' · 含大厅' : ''}</div>
      ${targets.some(t=>t.skins?.some(Boolean)) && payload.category!=='Lobby' ?
        '<div class="batch-hint">批量按所选皮肤的完整范围处理，包含与原皮共用的声音。只保存浏览中的筛选结果，可返回「找声音」勾选。</div>' : ''}
      <div class="batch-targets">${targets.map(({id,skins}) => {
        const e = ctx.source.entries.find(entry => entry.id === id)
        const label = e?.group !== 'champion' ? '' : skins ? ' · 皮肤 ' + skins.join('、') : ' · 全部皮肤'
        return `<div>${esc(e?.name || id)} <span class="batch-hint">${esc(id + label)}</span></div>`
      }).join('')}</div>
      ${isExport ? `<div>${formats[payload.format]}${payload.format === 'wem' ? '' : ` · ${samples[payload.sample_format]}`}
        ${payload.group_type ? ' · 按类型' : ''}${payload.group_event ? ' · 按事件' : ''}
        ${payload.group_event ? '<div class="batch-hint">同一音频关联多个事件时，会在每个事件目录保存一份。</div>' : ''}</div>` : ''}
      ${isExport ? `<div>保存位置<div class="mono">${esc(payload.output)}</div></div>` : ''}
    </div>
    <div class="modal-ft"><b>共 ${targets.length} 个对象</b><button value="apply" class="btn btn-primary">确认${actions[payload.action]}</button></div>
  </form>`
  view.append(dialog)
  dialog.showModal()
  return new Promise(resolve => {
    dialog.onclose = () => {
      dialog.remove()
      resolve(dialog.returnValue === 'apply')
    }
  })
}

async function chooseSkins(id) {
  const owner = view
  const {skins} = await ctx.api('details', {...ctx.source.scope, champion: id})
  if (view !== owner || !view.isConnected || view.closest('[hidden]') || !state.selected.has(id)) return
  const numbers = state.selected.get(id) ?? skins.map(s=>s.skin)
  await chooseSkin({skins,numbers,scope:{...ctx.source.scope,champion:id},signal:new AbortController().signal}, ids=>{
    if (view!==owner || !state.selected.has(id)) return
    state.preset = ''
    state.selected.set(id,ids.length===skins.length ? null : ids)
    renderList()
  },true)
}

function renderOptions() {
  const mode = state.action
  const modes = Object.keys(actions)
  const contents = mode === 'export' ? Object.keys(types) : ['all','category','onlyLobby']
  if (!contents.includes(state.filter)) state.filter = 'all'
  $('options').innerHTML = `
    <div class="batch-actions">${modes.map(m => chip('action', m, actions[m], m === mode)).join('')}</div>
    <div class="info-card">
      <div class="hero-row"><span>已选范围</span><b id="batch-count">${state.selected.size} 个对象</b></div>
      <div class="batch-label">音频内容</div>
        <div class="batch-line">${contents.map(k => chip('filter', k, types[k], state.filter === k)).join('')}</div>
      ${state.filter === 'category' ? `<input class="input mono" aria-label="原始分类" data-field="category" placeholder="如 Yasuo_Base_VO" value="${esc(state.category)}">` : ''}
      ${state.filter === 'onlyLobby' ? '<div class="batch-hint">仅处理英雄的选用语音、禁用语音和选人音效。每位英雄只取一次。</div>' : ''}
      <label class="batch-option" id="batch-lobby" ${canLobby() ? '' : 'hidden'}><input type="checkbox" data-field="lobby" ${state.lobby ? 'checked' : ''}>包含大厅${state.filter === 'VO' ? '选用、禁用语音' : state.filter === 'SFX' ? '选人音效' : '选用、禁用语音与选人音效'}</label>
    </div>
    ${mode === 'export' ? deliveryOptions() : '<div class="batch-hint">仅检查事件与音频的对应关系，不保存文件。</div>'}
    <button id="batch-go" class="btn btn-primary" data-b="start">${mode === 'export' ? `批量导出 · ${formats[state.format]}` : actions[mode]} →</button>`
  const advanced = $('options').querySelector('details')
  if (advanced) advanced.ontoggle = () => { if (advanced.isConnected) state.advanced = advanced.open }
  syncButton()
}

function canLobby() {
  return !['category', 'onlyLobby', 'MUS'].includes(state.filter) && ctx.source.entries.some(e => e.group === 'champion' && state.selected.has(e.id))
}

const advancedLabel = () => '高级设置 · ' + formats[state.format] + (state.hardlink && state.format !== 'wav' ? ' · 硬链接' : '')
const outputHint = () => state.output.trim() === ctx.settings.output ? '按语言、英雄或地图、皮肤和版本整理。' : '仅本次使用，按对象分目录。'
function deliveryOptions() {
  return `<div class="batch-line"><button class="btn btn-sec btn-xs" data-b="default-output">默认目录</button>
    <button class="btn btn-sec btn-xs" data-b="output">另存到其他目录…</button></div>
    <input class="input mono" data-field="output" aria-label="本次输出目录" value="${esc(state.output)}">
    <div class="batch-hint" id="batch-output-hint">${outputHint()}</div>
    <details ${state.advanced ? 'open' : ''}><summary>${advancedLabel()}</summary><div class="hero-row">
    <label>导出格式</label><div class="seg">${Object.keys(formats).map(f => `
      <button data-b="format" data-value="${f}" class="${state.format === f ? 'active' : ''}">${formats[f]}</button>`).join('')}</div></div>
    ${state.format !== 'wem' ? `<label class="hero-row">WAV 采样格式<select class="input" data-field="sample_format">
      ${Object.entries(samples).map(([id, name]) => `<option value="${id}" ${id === state.sample_format ? 'selected' : ''}>${name}</option>`).join('')}</select></label>` : ''}
    ${state.format !== 'wav' ? `<label class="batch-option"><input type="checkbox" data-field="hardlink" ${state.hardlink ? 'checked' : ''}>原件使用硬链接</label>
    <div class="batch-hint">同一盘上共用一份数据，节省空间。删除导出文件不影响原件，原地修改会改动原件。WAV 单独保存。</div>` : ''}
    <div class="batch-line">
      <label class="batch-option"><input type="checkbox" data-field="group_type" ${state.group_type ? 'checked' : ''}>按类型分目录</label>
      <label class="batch-option"><input type="checkbox" data-field="group_event" ${state.group_event ? 'checked' : ''}>按事件分目录</label>
    </div></details>`
}

function syncButton() {
  if ($('go')) $('go').disabled = busy() || !state.selected.size || (state.action === 'export' && !state.output.trim()) || (state.filter === 'category' && !state.category.trim())
}


function resultInfo(row) {
  const b = row.batch
  const r = row.relations
  const text = []
  if (b) text.push(`新增 ${b.written} · 复用 ${b.reused} · 不可用 ${b.unavailable}`)
  if (row.lobby_positions) text.push(`大厅音频 ${row.lobby_positions} 条`)
  if (r && (!row.lobby_positions || r.events || r.issues || r.missing_media)) text.push(`事件 ${r.events} · 关系未决 ${r.issues} · 缺媒体 ${r.missing_media}`)
  if (row.issue_counts && Object.keys(row.issue_counts).length) text.push(Object.entries(row.issue_counts).map(([id, n]) => `${issues[id] || id} ${n}`).join(' · '))
  if (row.multiple_sources) text.push(`同号多来源 ${row.multiple_sources}`)
  if (row.unavailable) text.push(`媒体不可用 ${row.unavailable}`)
  if (row.lobby_missing) text.push(`大厅音频缺失 · ${row.lobby_missing}`)
  return text.map(t => `<div class="batch-hint">${esc(t)}</div>`).join('')
}

const sections = {
  relation_issues: '关系未决', missing_media: '缺失媒体', ownership_issues: '归属问题', unresolved: '来源未决',
  export_errors: '导出失败', files: '导出清单'
}

const issues = {
  missing_target: '目标缺失', missing_bank: '音频库缺失', missing_event: '事件缺失', play_event: '关联事件未决',
  empty_branch: '分支为空', unsupported_node: '节点暂不支持', unsupported: '暂不支持',
  failed: '解析失败', partial: '部分未决', missing: '缺失'
}

function recordTitle(record) {
  if (typeof record !== 'object' || record === null) return String(record)
  return [
    issues[record.issue] || record.issue,
    record.id != null && `ID ${record.id}`, record.name, record.file || record.source, record.error
  ].filter(Boolean).join(' · ') || '查看记录'
}

async function downloadReport(task, api, button) {
  // 大报告逐对象生成，避免在浏览器中同时展开所有对象的记录。
  const head = await api('report', {id: task.id})
  const pieces = [JSON.stringify(head).slice(0, -1), ',"targets":[']
  const targets = task.result.targets
  for (const [target, row] of targets.entries()) {
    if (!button.isConnected) return
    button.textContent = `准备 ${target + 1} / ${targets.length}`
    const data = row.details ? await api('report', {id: task.id, target}) : row
    if (target) pieces.push(',')
    pieces.push(new Blob([JSON.stringify(data)]))
  }
  if (!button.isConnected) return
  const link = document.createElement('a')
  link.download = `lol-audio-${task.result.action}-${task.id}.json`
  link.href = URL.createObjectURL(new Blob([...pieces, ']}'], {type:'application/json'}))
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}

function showReport(task, context) {
  const result = task.result
  const dialog = document.createElement('dialog')
  dialog.className = 'batch-results'
  dialog.innerHTML = `<form method="dialog"><div class="modal-hd"><b>${esc(task.label)}</b>
    <button type="button" class="btn btn-sec btn-sm" data-download>导出完整 JSON</button><button aria-label="关闭">✕</button></div></form>
    <div class="modal-body">
      <div class="batch-error" role="alert" data-error></div>
      <div>${resultInfo(result.totals)}</div>
      ${result.error ? `<div class="batch-error">${esc(result.error)}</div>` : ''}
      ${result.targets.map((row, index) => `<details class="info-card" data-target="${index}" ${row.error || result.targets.length === 1 ? 'open' : ''}>
        <summary>${esc(row.target)} · ${statuses[row.status]} · ${row.positions ?? 0} 个位置</summary>
        ${resultInfo(row)}
        ${row.reason || row.error ? `<div class="batch-error">${esc(row.error || row.reason)}</div>` : ''}
        ${row.export ? `<div class="batch-hint mono">${esc(row.export)}</div>` : ''}
        <div class="batch-pages">${Object.entries(row.details || {}).map(([field, count]) =>
          `<button class="fchip" data-section="${esc(field)}">${esc(sections[field] || field)} (${count})</button>`).join('')}</div>
        <div data-page></div>
      </details>`).join('')}
    </div>`
  dialog.onclick = async e => {
    const button = e.target.closest('button')
    if (!button || button.closest('form') && button.type !== 'button') return
    if (button.hasAttribute('data-download')) {
      button.disabled = true
      const error = dialog.querySelector('[data-error]')
      error.textContent = ''
      try { await downloadReport(task, context.api, button) }
      catch (err) { error.textContent = err.message }
      finally {
        button.textContent = '导出完整 JSON'
        button.disabled = false
      }
      return
    }
    const section = button.dataset.section
    if (!section) return
    const box = button.closest('[data-target]')
    const area = box.querySelector('[data-page]')
    const page = Number(button.dataset.index || 0)
    for (const chip of box.querySelectorAll('.fchip')) chip.classList.toggle('active', chip.dataset.section === section)
    const loading = document.createElement('div')
    loading.textContent = '读取中…'
    area.replaceChildren(loading)
    try {
      const {pages, records} = await context.api('report', {id:task.id, target:Number(box.dataset.target), section, page})
      if (!loading.isConnected) return
      const step = (delta, text) => `<button class="btn btn-xs btn-sec" data-section="${esc(section)}" data-index="${page+delta}" ${page+delta < 0 || page+delta >= pages ? 'disabled' : ''}>${text}</button>`
      area.innerHTML = `<div class="batch-pages">${step(-1, '上一页')}<span class="batch-hint">第 ${page+1} / ${pages} 页</span>${step(1, '下一页')}</div>
        <div class="batch-records">${records.map(r => `<details><summary>${esc(recordTitle(r))}</summary><pre class="mono">${esc(JSON.stringify(r, null, 2))}</pre></details>`).join('')}</div>`
    } catch (err) { loading.textContent = err.message }
  }
  document.body.append(dialog)
  dialog.onclose = () => dialog.remove()
  dialog.showModal()
}

function updateTask(next) {
  task = next
  if (!view?.isConnected || !$('task')) return
  syncButton()
  if (!task) {
    $('task').innerHTML = ''
    return
  }
  const result = task.result
  const {phase, index, completed, target, total} = task.progress || {}
  const dest = result?.output
  const errors = task.error || result?.error || result?.targets?.find(r => r.error)?.error
  const bar = phase === 'media' ? completed : (index || 1) - (phase === 'done' ? 0 : 1)
  $('task').innerHTML = `<div class="info-card">
    <div class="hero-row"><b>${esc(task.label)}</b><span class="badge ${task.status === 'ok' ? 'b-ok' : task.status === 'failed' ? 'b-err' : 'b-warn'}">${statuses[task.status]}</span></div>
    ${busy() ? `<progress ${total ? `value="${bar}" max="${total}"` : ''}></progress>
      <div class="batch-hint">${esc(target || '准备任务')} ${total ? (phase === 'media' ? `· 媒体 ${completed}/${total}` : `· 对象 ${index}/${total}`) : ''}</div>` : ''}
    ${errors ? `<div class="batch-error">${esc(errors)}</div>` : ''}
    ${result?.totals ? resultInfo(result.totals) : ''}
    <div class="batch-line">
      ${task.status === 'running' ? '<button class="btn btn-sec btn-xs" data-b="cancel">取消任务</button>' : ''}
      ${result?.targets?.length ? '<button class="btn btn-sec btn-xs" data-b="results">逐项结果</button>' : ''}
      ${dest ? '<button class="btn btn-sec btn-xs" data-b="open">打开目录</button>' : ''}
      ${task.retryable ? `<button class="btn btn-sec btn-xs" data-b="retry-failed">仅重试失败项（${task.retryable.targets} 个对象${task.retryable.files ? ' · ' + task.retryable.files + ' 个文件' : ''}）</button>` : ''}
      ${['partial', 'failed', 'cancelled'].includes(task.status) ? '<button class="btn btn-sec btn-xs" data-b="retry">按原范围重试</button>' : ''}
    </div>
  </div>`
}

async function startTask() {
  if (busy()) return
  const mode = state.action
  const scope = ctx.source.scope
  const category = state.filter === 'onlyLobby' ? 'Lobby' : state.filter === 'category' ? state.category.trim() : ''
  const payload = {
    kind: 'batch', scope, targets: [...state.selected].map(([id, skins]) => ({id, skins})),
    filter: state.filter === 'onlyLobby' ? 'category' : state.filter, category,
    lobby: category === 'Lobby' || (state.lobby && canLobby())
  }
  if (payload.filter === 'category' && !payload.category) throw new Error('请填写原始分类')
  if (payload.filter === 'category' && payload.category === 'Lobby' && payload.targets.some(t => t.id.startsWith('map:'))) throw new Error('大厅分类仅适用于英雄，请取消已选地图')
  if (mode === 'export') {
    payload.output = state.output.trim()
    payload.format = state.format
    payload.sample_format = state.sample_format
    payload.group_type = !!state.group_type
    payload.group_event = !!state.group_event
    payload.organized = payload.output === ctx.settings.output
    payload.hardlink = !!state.hardlink && state.format !== 'wav'
    if (!payload.output) throw new Error('请选择输出目录')
  }
  const count = payload.targets.length
  if (!count) throw new Error('本次没有可用目标')
  payload.action = mode
  payload.label = `${actions[mode]} · ${count} 个对象${payload.format ? ' · ' + formats[payload.format] : ''}`
  const owner = state
  if (!await confirmTask(payload) || state !== owner) return
  const created = await ctx.start(payload)
  if (mode === 'export') {
    owner.output = ctx.settings.output
    ctx.settings.format = owner.format
    ctx.save()
    renderOptions()
  }
  updateTask(created)
}

async function handleClick(event) {
  const btn = event.target.closest('[data-b]')
  if (!btn) return
  const {b, value} = btn.dataset
  const {selected} = state
  if (b === 'preset') {
    selected.clear()
    for (const e of ctx.source.entries) {
      if ((value === 'all' && !e.special) || categoryOf(e) === value) selected.set(e.id, null)
    }
    state.preset = value
    state.tab = value === 'special' || ctx.source.entries.every(e => e.special) ? 'special' : 'all'
    state.search = ''
    view.querySelector('[data-field=search]').value = ''
    renderList(true)
  } else if (b === 'tab') {
    state.tab = value
    renderList(true)
  } else if (b === 'toggle' || b === 'add' || b === 'remove') {
    // 先固定点击时实际可见的集合，避免“已选”页在修改选择时扩展到全部。
    const ids = b === 'toggle' ? [value] : filtered().map(e => e.id)
    const adding = b === 'toggle' ? btn.checked : b === 'add'
    for (const id of ids) {
      if (!adding) selected.delete(id)
      else if (!selected.has(id)) selected.set(id, null)
    }
    state.preset = ''
    renderList()
  } else if (b === 'skins') await chooseSkins(value)
  else if (b === 'paste') pasteTargets()
  else if (['action', 'filter', 'format'].includes(b)) {
    state[b] = value
    renderOptions()
    updateTask(task)
  } else if (b === 'default-output') {
    state.output = ctx.settings.output
    renderOptions()
    updateTask(task)
  } else if (b === 'output') {
    const owner = view
    const path = await ctx.pick('directory')
    if (path && owner === view) {
      state[b] = path
      renderOptions()
      updateTask(task)
    }
  } else if (b === 'start') await startTask()
  else if (b === 'cancel') await ctx.cancel()
  else if (b === 'retry') await ctx.retry()
  else if (b === 'retry-failed') await ctx.retryFailed()
  else if (b === 'open') await ctx.openFolder(task.result.folder || task.result.output)
  else if (b === 'results') showReport(task, ctx)
}


export {mountBatch, updateTask, resultInfo, addTarget, showReport}
