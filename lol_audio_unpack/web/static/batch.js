import {esc, avatar, observePortraits} from './common.js'
import {chooseFamily, chooseMusic, chooseSkin} from './skins.js'
import {entryMatcher} from './hero-search.js'
import {batchMusic} from './batch-matches.js'
import {persist} from './preferences.js'
import {revealChange, selectChoice, updateSegments} from './interaction.js'

// 等待原生 dialog 的离场过渡，关闭的业务处理仍在 close 事件中立即执行。
function retire(dialog) {
  Promise.allSettled(dialog.getAnimations().map(animation=>animation.finished)).then(()=>dialog.remove())
}

const actions = {archive: '保存到媒体库', export: '导出音频', audit: '检查事件'}
const statuses = {running: '进行中', cancelling: '正在取消', cancelled: '已取消', partial: '部分完成', failed: '失败', ok: '完成', skipped: '跳过'}
const modes = {archive: '批量入库', export: '音频导出', audit: '事件检查'}
const types = {all: '全部', VO: '语音', SFX: '音效', MUS: '音乐', onlyLobby: '仅选人'}
const lobbyLabels = {all: '选用语音、禁用语音和选人音效', VO: '选用语音和禁用语音', SFX: '选人音效'}
const samples = {pcm16: 'PCM 16 位', pcm24: 'PCM 24 位', pcm32: 'PCM 32 位', float: '浮点 32 位', auto: '自动'}
const formats = {wav: 'WAV', wem: '原始文件', both: '两种格式'}
const preferences = ['hardlink', 'format', 'sample_format', 'group_type', 'group_event', 'separate']
let state, ctx, view, task, music, range, noticeTimer

// 头像和计数以英雄为单位，选择和提交始终保留各模式自己的内部名和皮肤序号。
function groupEntries(entries) {
  const groups = new Map(entries.filter(e => !e.special).map(e => [e.id, [e]]))
  for (const entry of entries) {
    if (!entry.special) continue
    const group = groups.get(entry.prime_alias)
    if (group?.length === 1) group.push(entry)
    else groups.set(entry.id, [entry])
  }
  return groups
}

const isSelected = id => state.groups.get(id).some(e => state.selected.has(e.id))
const targetsOf = group => group.filter(e => state.selected.has(e.id)).map(e => ({id: e.id, skins: state.selected.get(e.id)}))

function mountBatch(root, context) {
  ctx = context
  leaveBatch()
  const key = JSON.stringify([ctx.source.scope, ctx.source.builds, ctx.source.entries.map(e => [e.id, e.prime_alias])])
  if (state?.key !== key) {
    state = {
      key, selected: new Map(), preset: '', tab: 'all', search: '', scroll: 0,
      action: 'export', filter: 'all', advanced: false, lobby: true, unique_only: false
    }
  }
  if (state.source !== ctx.source) {
    state.source = ctx.source
    music = batchMusic(ctx.api, ctx.source.scope, () => renderList())
  }
  state.groups = groupEntries(ctx.source.entries)
  if (state.defaultOutput !== ctx.settings.output) state.output = state.defaultOutput = ctx.settings.output
  for (const field of preferences) state[field] = ctx.settings[field]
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
        <div class="batch-label" id="batch-preset-hint"></div>
        <button class="btn btn-sec btn-sm batch-paste" data-b="paste">粘贴多个 ID…</button>
      </div>
    </aside>
    <section class="col col-mid">
      <div class="mid-hero-hd">
        <div class="hero-row">
          <b>选择对象</b>
          <div class="batch-line">
            <input class="input" type="search" aria-label="搜索批量对象" placeholder="搜英雄、外号或地图…" data-field="search" value="${esc(state.search)}">
            <button class="btn btn-sec btn-xs" data-b="add">全选当前</button>
            <button class="btn btn-ghost btn-xs" data-b="remove">取消当前</button>
            <button class="btn btn-ghost btn-xs" data-b="preset" data-value="clear">清空全部</button>
          </div>
        </div>
        <div class="batch-tools">
          <div class="filter-bar" id="batch-tabs"></div>
          <div id="batch-scan" role="status" hidden>
            <span></span>
            <progress aria-label="查找英雄音乐" hidden></progress>
            <button class="btn btn-ghost btn-xs" data-b="recheck" hidden>重试</button>
          </div>
        </div>
      </div>
      <div class="mid-scroll" id="batch-list"></div>
    </section>
    <aside class="col col-right">
      <div class="right-hd"><b>批量任务</b><span class="batch-hint" data-tip="${esc(ctx.source.label)}">${esc(ctx.source.label)}</span></div>
      <div class="right-scroll">
        <div id="batch-options">
          <div class="batch-actions seg" role="group" aria-label="任务类型"></div>
          <div class="batch-fields">
            <div class="hero-row"><b id="batch-scope"></b><span id="batch-count"></span></div>
            <div class="batch-contents seg" role="group" aria-label="音频内容"></div>
            <div id="batch-filter-options">
              <label class="batch-option" id="batch-lobby"><input type="checkbox" data-field="lobby"><span></span></label>
              <div id="batch-lobby-info" hidden></div>
              <div id="batch-unique">
                <label class="batch-option"><input type="checkbox" data-field="unique_only">仅取独有音频</label>
                <div class="batch-hint"></div>
              </div>
            </div>
          </div>
          <div id="batch-action-options"></div>
        </div>
        <div id="batch-task" aria-live="polite"></div>
      </div>
    </aside>`
  view.onclick = e => handleClick(e).catch(error => ctx.toast(error.message))
  view.oninput = e => {
    const key = e.target.dataset.field
    if (!key) return
    state[key] = e.target.type === 'checkbox' ? e.target.checked : e.target.value
    if (preferences.includes(key)) persist({[key]:state[key]})
    if (key === 'search' || key === 'unique_only' || key === 'lobby') renderList(true)
    if (key === 'group_event') updateScope()
    if (key === 'output') $('output-hint').textContent = outputHint()
    if (key === 'hardlink') $('options').querySelector('summary').textContent = advancedLabel()
    if (key === 'output') syncButton()
  }
  renderList()
  renderDelivery()
  updateTask(ctx.task)
}

export function leaveBatch() {
  music?.stop()
  clearTimeout(noticeTimer)
}

const $ = id => view.querySelector(`#batch-${id}`)
const busy = () => ['running', 'cancelling'].includes(task?.status)
function renderChoices(group, key, options) {
  updateSegments(group, options, state[key], 'value', group.classList.contains('seg') ? '' : 'fchip')
  for (const button of group.children) button.dataset.b = key
}

function filters() {
  const active = state.action !== 'audit'
  return {
    unique_only: active && state.unique_only,
    filter: !active ? 'all' : onlyLobby() ? 'category' : state.filter,
    category: onlyLobby() ? 'Lobby' : '',
    lobby: onlyLobby() || (active && state.lobby && !!lobbyLabels[state.filter])
  }
}

const onlyLobby = () => state.action !== 'audit' && state.filter === 'onlyLobby'
const onlyMusic = () => state.action !== 'audit' && state.filter === 'MUS'
const includesMap = () => range.selected.some(({group}) => group[0].group === 'map')
const hasHero = () => range.selected.some(({group}) => group[0].group === 'champion')

// 选择记录只在用户主动操作时修改。计数、确认和提交都取同一份有效范围。
function contentRange() {
  const test = entryMatcher(state.search)
  const available = [], selected = [], visible = [], failures = []
  const chosen = [], others = []
  let pending = 0, waiting = false, incomplete = false, found = 0, hidden = 0, maps = 0
  for (const group of state.groups.values()) {
    const [entry] = group
    const checked = isSelected(entry.id)
    const current = (state.tab === 'all' || state.tab === entry.group || (state.tab === 'selected' && checked)) && group.some(test)
    const targets = checked ? targetsOf(group) : group.map(e => ({id:e.id, skins:null}))
    let effective = targets
    if (entry.group === 'map') {
      maps++
      if (onlyLobby()) continue
    } else if (onlyMusic()) {
      const needed = checked || current
      if (needed) (checked ? chosen : others).push(targets.map(t => t.id))
      if (targets.some(t => !music.get(t.id))) {
        if (needed) pending++
        else incomplete = true
        if (checked) waiting = true
        continue
      }
      effective = []
      let failed = false
      for (const {id,skins} of targets) {
        const row = music.get(id)
        if (row.error) {
          if (needed) failures.push({id, error:row.error, checked})
          failed = true
          continue
        }
        const hits = row.skins.filter(s => !skins || skins.includes(s.skin))
        if (hits.length) effective.push({id, skins:hits.map(s => s.skin)})
      }
      if (!effective.length) {
        if (needed && !failed) hidden++
        continue
      }
      if (needed) found++
    }
    const item = {group, targets:effective}
    available.push(item)
    if (checked) selected.push(item)
    if (current) visible.push(item)
  }
  if (onlyMusic()) music.check([...chosen, ...others])
  else music.stop()
  return {available, selected, visible, failures, pending, waiting, incomplete, found, hidden, maps, total:chosen.length+others.length}
}

function updateScan() {
  const box = $('scan')
  const {pending, total, found, hidden, failures, maps} = range
  const bar = box.querySelector('progress')
  const retry = box.querySelector('button')
  const message = box.querySelector('span')
  const wasError = !retry.hidden
  const running = !!pending
  const finished = !running && !bar.hidden && onlyMusic() && total > 0
  const showMaps = onlyLobby() && maps && box.dataset.filter !== 'onlyLobby'
  const changed = box.dataset.filter !== state.filter || state.action === 'audit'
  box.dataset.filter = state.action === 'audit' ? '' : state.filter
  bar.hidden = !running
  retry.hidden = running || !failures.length
  if (running) {
    bar.max = total
    bar.value = total - pending
    message.textContent = `正在查找英雄音乐 · ${bar.value}/${total} · 已找到 ${found} 位`
  } else if (failures.length) {
    message.textContent = `${failures.length} 个来源读取失败，未计入本次范围`
    message.dataset.tip = failures.map(f => f.id + ' · ' + f.error).join('\n')
  } else if (finished) {
    message.textContent = `找到 ${found} 位有音乐的英雄 · 已隐藏 ${hidden} 位`
  } else if (showMaps) {
    message.textContent = `仅选人已隐藏 ${maps} 个地图及公共资源`
  } else if (!changed && !box.hidden && !wasError && noticeTimer) return
  if (retry.hidden) delete message.dataset.tip
  clearTimeout(noticeTimer)
  noticeTimer = undefined
  box.hidden = !running && !failures.length && !finished && !showMaps
  if (!box.hidden && !running && !failures.length) {
    noticeTimer = setTimeout(() => box.hidden = true, 3800)
  }
}

function objectTile(entry) {
  const id = esc(entry.id)
  const [, classic] = state.groups.get(entry.id)
  const info = [entry.name, entry.group === 'map' && entry.title, entry.special, entry.id !== entry.name && entry.id, classic && `含经典模式 ${classic.id}`,
    entry.number != null && '#' + entry.number].filter(Boolean).join(' · ')
  const name = entry.group === 'map' && entry.number === 0 ? '公共资源' : entry.name
  return `<div class="batch-tile${entry.group === 'map' ? ' map' : ''}">
    <label data-tip="${esc(info)}">
      <input type="checkbox" data-b="toggle" data-value="${id}" aria-label="${esc(entry.name)}">
      ${avatar(entry, 56)}
      <span class="batch-name">${esc(name)}</span>
      ${entry.group === 'champion' ? '<span class="batch-music" hidden></span>' : ''}
    </label>
    ${entry.group === 'champion' ? `<button class="skin-pill-btn" data-b="skins" data-value="${id}" hidden></button>` : ''}
  </div>`
}

function scopeLabel(entry) {
  const [, classic] = state.groups.get(entry.id)
  const ordinary = state.selected.get(entry.id)
  const special = classic && state.selected.get(classic.id)
  if (classic && ordinary !== undefined && special !== undefined) {
    if (ordinary === null && special === null) return '普通＋经典'
    if (ordinary?.length === 1 && special?.length === 1 && ordinary[0] === special[0]) return `双模式 #${ordinary[0]}`
    return '双模式自选'
  }
  const mode = classic ? special !== undefined ? '经典' : '普通' : ''
  const skins = special !== undefined ? special : ordinary
  if (!skins) return mode ? '仅' + mode + '模式' : '全部皮肤'
  if (skins.length === 1) return !skins[0] ? mode + '原皮肤' : `${mode || '皮肤'} #${skins[0]}`
  return `${mode || '已选'} ${skins.length} 款`
}

function updateTile(tile, {group:[entry], targets}) {
  const checked = isSelected(entry.id)
  tile.querySelector('input').checked = checked
  const button = tile.querySelector('button')
  if (!button) return
  const names = tile.querySelector('.batch-music')
  names.hidden = !onlyMusic()
  if (onlyMusic()) {
    const skins = targets.flatMap(t => music.get(t.id).skins.filter(s => t.skins.includes(s.skin)))
    names.textContent = skins.map(s => s.name).join('\n')
    names.dataset.tip = skins.map(s => s.name + ' #' + s.skin).join(' · ')
  }
  button.hidden = !checked
  if (!checked) return
  const label = onlyMusic() ? targets.flatMap(t => t.skins).map(n => '#' + n).join('、') : scopeLabel(entry)
  if (button.textContent === label + ' ▾') return
  button.textContent = label + ' ▾'
  button.setAttribute('aria-label', `${entry.name} ${label}`)
  button.dataset.tip = `选择${entry.name}的皮肤 · ${label}`
}

function renderScopes() {
  const {available, selected} = range
  const all = [...state.groups.values()]
  const heroes = all.filter(([e]) => e.group === 'champion')
  const maps = onlyLobby() ? 0 : range.maps
  const classics = ctx.source.entries.filter(e => e.special)
  const groups = [['all', '全部']]
  if (heroes.length) groups.push(['champion', '英雄'])
  if (maps) groups.push(['map', '地图'])

  // 快捷选择重设整个范围。未查过的分组不预报数量，也不为了显示数量额外发起查询。
  const musicCount = groups => {
    if (!onlyMusic()) return groups.length
    if (groups.some(group => group.some(e => !music.get(e.id)?.skins))) return null
    return groups.filter(group => group.some(e => music.get(e.id).skins.length)).length
  }
  const heroCount = musicCount(heroes)
  const counts = {all: heroCount == null ? null : heroCount + maps, champion:heroCount, map:maps}
  const presets = groups.map(([id,label]) => [id, id === 'all' ? '全部对象' : '全部' + label, counts[id]])
  if (classics.length) presets.push(['classic','仅经典模式',musicCount(classics.map(e => [e]))])
  $('presets').innerHTML = presets.map(([id, label, n]) => `
    <button class="roster-item ${state.preset === id ? 'active' : ''}" data-b="preset" data-value="${id}" ${n === 0 ? 'disabled' : ''}>
      <span>${label}</span><span class="mono">${n ?? (range.pending ? '…' : '')}</span>
    </button>`).join('')
  const hint = $('preset-hint')
  hint.hidden = !onlyMusic() && !classics.length
  hint.textContent = onlyMusic()
    ? '快捷选择会重选完整范围。只勾选当前音乐结果，请用「全选当前」。'
    : '勾选英雄包含普通和经典模式。点头像下的皮肤按钮可单独选择。'
  const tabs = groups.map(([id,label]) => {
    const n = available.filter(({group}) => id === 'all' || group[0].group === id).length
    const unknown = onlyMusic() && id !== 'map' && !range.pending && range.incomplete
    return [id, `${label} (${unknown ? '…' : n})`]
  })
  tabs.push(['selected', `已选 (${selected.length})`])
  renderChoices($('tabs'), 'tab', tabs)
}

function renderList(reset = false) {
  if (onlyLobby() && state.tab === 'map') state.tab = 'all'
  range = contentRange()
  const focused = document.activeElement
  const list = $('list')
  const switching = list.dataset.tab && state.tab !== list.dataset.tab
  list.dataset.tab = state.tab
  const oldIndex = list.contains(focused) ? [...list.children].indexOf(focused.closest('.batch-tile')) : -1
  renderScopes()
  updateScan()
  for (const key of ['add','remove']) view.querySelector(`[data-b="${key}"]`).disabled = !!range.pending
  const visible = range.visible
  // 普通勾选和切换皮肤不重建宫格，保留头像、焦点和滚动位置。
  const ids = visible.map(item => item.group[0].id).join(',')
  if (reset || list.dataset.ids !== ids || !visible.length) {
    list.dataset.ids = ids
    const empty = range.pending ? '正在查找有音乐的英雄…' : '没有符合条件的对象'
    list.innerHTML = visible.map(item => objectTile(item.group[0])).join('') || `<div class="batch-label">${empty}</div>`
    list.scrollTop = reset ? 0 : state.scroll
    observePortraits()
  }
  visible.forEach((entry, index) => updateTile(list.children[index], entry))
  if (switching) revealChange(list)
  if (oldIndex !== -1 && !focused.isConnected) {
    const next = list.children[Math.min(oldIndex, visible.length - 1)]?.querySelector('input')
    const target = next || $('tabs').querySelector('.active')
    target.focus({preventScroll:true})
  } else if (focused?.matches('[data-b="tab"],[data-b="preset"]') && !focused.isConnected) {
    view.querySelector(`[data-b="${focused.dataset.b}"][data-value="${focused.dataset.value}"]`)?.focus({preventScroll:true})
  }
  list.onscroll = () => {state.scroll = list.scrollTop}
  if (reset) state.scroll = 0
  $('count').textContent = `已选 ${range.selected.length} 个对象`
  updateScope()
  syncButton()
}

function showSelected() {
  state.tab = 'selected'
  state.search = ''
  state.preset = ''
  view.querySelector('[data-field=search]').value = ''
  renderList(true)
}

function addTarget(target, skins = null) {
  const additions = target instanceof Map ? target : new Map([[target,skins]])
  const entries = new Map(ctx.source.entries.map(e=>[e.id,e]))
  if ([...additions.keys()].some(id=>!entries.has(id))) return ctx.toast('该对象不在当前来源中')
  for (const [id,numbers] of additions) {
    const previous = state.selected.get(id)
    if (entries.get(id).group !== 'champion' || previous === null || numbers === null) state.selected.set(id, null)
    else if (numbers.length) state.selected.set(id, [...new Set([...(previous || []), ...numbers])].sort((a,b) => a - b))
  }
  showSelected()
}

function pasteTargets() {
  const owner = view
  const dialog = document.createElement('dialog')
  dialog.className = 'batch-skins'
  dialog.innerHTML = `<form method="dialog">
    <div class="modal-hd"><b>按 ID 添加对象</b><button value="close" aria-label="关闭">✕</button></div>
    <div class="modal-body">
      <span class="batch-hint">用空格、逗号或换行分隔。英雄编号和内部名只添加对应模式。编号重复时用 hero:11 或 map:11 区分。</span>
      <textarea class="input mono" rows="4" placeholder="Annie, Jade_Annie, map:11" aria-label="批量对象 ID" autofocus></textarea>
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
    retire(dialog)
    if (dialog.returnValue !== 'apply' || apply.disabled || owner !== view) return
    for (const id of found) if (!state.selected.has(id)) state.selected.set(id, null)
    showSelected()
  }
  view.append(dialog)
  dialog.showModal()
}

function targetSummary({group, targets}, lobby) {
  const rows = targets.map(({id, skins}) => {
    const entry = group.find(e => e.id === id)
    const mode = group.length > 1 ? (entry.special ? '经典' : '普通') + ' · ' : ''
    const label = entry.group !== 'champion' || lobby ? '' : skins ? ' · 皮肤 ' + skins.join('、') : ' · 全部皮肤'
    return `<div class="batch-hint">${esc(mode + id + label)}</div>`
  })
  return `<div>${esc(group[0].name)}${rows.join('')}</div>`
}

function confirmTask(payload, groups) {
  const dialog = document.createElement('dialog')
  dialog.className = 'batch-skins'
  const isExport = payload.action === 'export'
  dialog.innerHTML = `<form method="dialog">
    <div class="modal-hd"><b>确认${actions[payload.action]}</b><button value="cancel" aria-label="关闭">✕</button></div>
    <div class="modal-body">
      <div><b>${esc(ctx.source.label)}</b></div>
      ${payload.action === 'audit' ? '' : `<div>音频内容 · ${payload.category === 'Lobby'
        ? '仅英雄选人阶段的' + lobbyLabels.all
        : types[payload.filter] + (payload.lobby ? ' · 含' + lobbyLabels[payload.filter] : '')}</div>`}
      ${payload.action !== 'audit' && hasHero() ? `<div class="batch-hint">${scopeHint(payload.unique_only)}</div>` : ''}
      ${range.failures.filter(f => f.checked).map(f => `<div class="batch-error">${esc(f.id)} 音乐读取失败，本次不处理 · ${esc(f.error)}</div>`).join('')}
      <div class="batch-targets">${groups.map(group => targetSummary(group,payload.category==='Lobby')).join('')}</div>
      ${isExport ? `<div>${formats[payload.format]}${payload.format === 'wem' ? '' : ` · ${samples[payload.sample_format]}`}
        ${payload.group_type ? ' · 按类型' : ''}${payload.group_event ? ' · 按事件' : ''}
        ${hasHero() ? `<div class="batch-hint">${payload.separate ? '按来源分别导出，保留重复原件。' : '同一英雄本次所选范围内，相同原件只导出一份。'}</div>` : ''}
        ${payload.group_event ? '<div class="batch-hint">同一音频关联多个事件时，会在每个事件目录保存一份。</div>' : ''}</div>` : ''}
      ${isExport ? `<div>导出到<div class="mono">${esc(payload.output)}</div></div>` : ''}
      ${payload.action === 'audit' ? '<div class="batch-hint">只检查对应关系，不写入媒体库或导出文件。</div>' :
        `<div>${isExport ? '原件同时保留在媒体库' : '保存到媒体库'}<div class="mono">${esc(ctx.settings.library)}</div></div>
        <div class="batch-hint">${payload.hardlink ? '原始文件与库内原件须在同一卷，共用一份数据。原地修改会影响原件。WAV 单独保存。'
          : isExport ? '媒体库保留原件，导出文件另占空间。' : '相同内容只保存一份。可离线试听，之后按需导出。'}</div>`}
    </div>
    <div class="modal-ft"><b>共 ${groups.length} 个对象</b><button value="apply" class="btn btn-primary">确认${actions[payload.action]}</button></div>
  </form>`
  view.append(dialog)
  dialog.showModal()
  return new Promise(resolve => {
    dialog.onclose = () => {
      retire(dialog)
      resolve(dialog.returnValue === 'apply')
    }
  })
}

async function chooseSkins(id) {
  const owner = view
  const group = state.groups.get(id)
  const scope = {...ctx.source.scope,champion:id}
  const signal = new AbortController().signal
  if (onlyMusic() || group.length === 2) {
    const selected = new Map(targetsOf(group).map(t => [t.id,t.skins]))
    const apply = selection => {
      if (view!==owner || !isSelected(id)) return
      state.preset = ''
      for (const entry of group) {
        if (selection.has(entry.id)) state.selected.set(entry.id,selection.get(entry.id))
        else state.selected.delete(entry.id)
      }
      renderList()
    }
    if (onlyMusic()) {
      const [ordinary,classic] = group.map(e => ({alias:e.id, skins:music.get(e.id)?.skins || []}))
      return chooseMusic({ordinary,classic,selected,signal}, apply)
    }
    return chooseFamily({scope, classic:group[1].id, selected, signal}, apply, true)
  }
  const {skins} = await ctx.api('details', scope)
  if (view !== owner || !view.isConnected || view.closest('[hidden]') || !state.selected.has(id)) return
  const numbers = state.selected.get(id) ?? skins.map(s=>s.skin)
  await chooseSkin({skins,numbers,scope,signal}, ids=>{
    if (view!==owner || !state.selected.has(id)) return
    state.preset = ''
    state.selected.set(id,ids.length===skins.length ? null : ids)
    renderList()
  },true)
}

function renderDelivery() {
  const mode = state.action
  const focused = document.activeElement
  renderChoices(view.querySelector('.batch-actions'), 'action', Object.entries(modes))
  $('action-options').innerHTML = `
    ${mode === 'export' ? deliveryOptions() : mode === 'archive' ?
      `<div class="batch-fields batch-delivery">
        <b>本地媒体库</b>
        <div class="batch-hint mono">${esc(ctx.settings.library)}</div>
        <div class="batch-hint">保留所选原件和版本信息，便于离线试听。相同内容只存一份，不另外生成导出文件。</div>
      </div>` : '<div class="batch-hint">检查范围包含没有关联音频的事件，不能按音频类型筛选。检查不保存文件。</div>'}
    <button id="batch-go" class="btn btn-primary" data-b="start">${mode === 'export' ? `批量导出 · ${formats[state.format]}` : actions[mode]} →</button>`
  updateScope()
  const advanced = $('options').querySelector('details')
  if (advanced) {
    const formats = advanced.querySelector('.seg')
    selectChoice(formats, formats.querySelector('.active'))
    advanced.ontoggle = () => { if (advanced.isConnected) state.advanced = advanced.open }
  }
  if (!focused?.isConnected && focused?.matches('[data-b="default-output"],[data-b="output"]')) {
    $('options').querySelector(`[data-b="${focused.dataset.b}"]`)?.focus({preventScroll:true})
  }
  syncButton()
}

function scopeHint(unique) {
  if (!unique) return onlyLobby() ? '包含所选模式的共用选人音频。' : '包含所选皮肤共用的声音，无需另选原皮。'
  if (onlyLobby()) return '若选普通模式，保留全部选人音频。经典模式只取与普通版不同的选人音频。'
  return '普通皮肤跳过与原皮或主款共用的声音，已选原皮保留。经典模式只取普通版所有皮肤都没有的声音。' +
    (includesMap() ? '地图不受影响。' : '')
}

function updateScope() {
  const audit = state.action === 'audit'
  view.classList.toggle('lobby-only', onlyLobby())
  view.classList.toggle('music-only', onlyMusic())
  $('scope').textContent = audit ? '检查范围' : '音频内容'
  const contents = view.querySelector('.batch-contents')
  contents.hidden = audit
  const options = $('filter-options')
  options.hidden = audit
  if (audit) return
  renderChoices(contents, 'filter', Object.entries(types))
  const heroOptions = !range.selected.length || hasHero()
  const include = lobbyLabels[state.filter] && heroOptions
  $('unique').hidden = !heroOptions
  $('unique').querySelector('input').checked = state.unique_only
  $('unique').querySelector('.batch-hint').textContent = scopeHint(state.unique_only)
  const separate = view.querySelector('[data-field="separate"]')
  if (separate) {
    separate.closest('label').hidden = !heroOptions
    separate.checked = !!state.group_event || state.separate
    separate.disabled = !!state.group_event
  }
  $('lobby').hidden = !include
  $('lobby').querySelector('input').checked = state.lobby
  $('lobby').querySelector('span').textContent = include ? '包含' + lobbyLabels[state.filter] : ''
  const message = $('lobby-info')
  message.hidden = !onlyLobby()
  message.className = 'batch-hint'
  message.textContent = '只处理' + lobbyLabels.all + '，按所选模式获取，不分皮肤。'
}

const advancedLabel = () => '高级设置 · ' + formats[state.format] + (state.hardlink && state.format !== 'wav' ? ' · 硬链接' : '')
const outputHint = () => state.output.trim() === ctx.settings.output ? '按语言、英雄或地图、皮肤和版本整理。' : '仅本次使用，按对象分目录。'
function deliveryOptions() {
  return `<div class="batch-fields batch-delivery">
      <div class="hero-row">
        <label for="batch-output"><b>本次导出目录</b></label>
        <button class="btn btn-ghost btn-xs" data-b="default-output">恢复默认目录</button>
      </div>
      <div class="batch-path">
        <input class="input mono" data-field="output" id="batch-output" value="${esc(state.output)}">
        <button class="btn btn-sec btn-sm" data-b="output" aria-label="另存到其他目录">浏览…</button>
      </div>
      <div class="batch-hint" id="batch-output-hint">${outputHint()}</div>
      <div class="batch-hint">原件同时保留在媒体库。只需原件时，选择「批量入库」。</div>
    </div>
    <details class="batch-advanced" ${state.advanced ? 'open' : ''}>
      <summary>${advancedLabel()}</summary>
      <div class="batch-fields">
        <b>导出格式</b>
        <div class="seg" role="group" aria-label="导出格式">${Object.keys(formats).map(f => `
          <button data-b="format" data-value="${f}" class="${state.format === f ? 'active' : ''}" aria-pressed="${state.format === f}">${formats[f]}</button>`).join('')}</div>
        <div id="batch-format-fields">
          <div class="batch-sample" id="batch-sample" ${state.format === 'wem' ? 'hidden' : ''}>
            <label for="batch-sample-format">WAV 采样格式</label>
            <select class="input" data-field="sample_format" id="batch-sample-format">
              ${Object.entries(samples).map(([id, name]) => `<option value="${id}" ${id === state.sample_format ? 'selected' : ''}>${name}</option>`).join('')}
            </select>
          </div>
          <div id="batch-hardlink" ${state.format === 'wav' ? 'hidden' : ''}>
            <label class="batch-option"><input type="checkbox" data-field="hardlink" ${state.hardlink ? 'checked' : ''}>原件使用硬链接</label>
            <div class="batch-hint">同一盘上共用一份数据，节省空间。删除导出文件不影响原件，原地修改会改动原件。WAV 单独保存。</div>
          </div>
        </div>
        <div class="batch-line batch-grouping">
          <label class="batch-option"><input type="checkbox" data-field="group_type" ${state.group_type ? 'checked' : ''}>按类型分目录</label>
          <label class="batch-option"><input type="checkbox" data-field="group_event" ${state.group_event ? 'checked' : ''}>按事件分目录</label>
        </div>
        <label class="batch-option"><input type="checkbox" data-field="separate">按来源分别导出，保留重复原件</label>
        <div class="batch-hint">以上设置自动保存。按事件分目录时会保留各来源的文件。</div>
      </div>
    </details>`
}

function changeFormat(format) {
  if (state.format === format) return
  state.format = format
  persist({format})
  const fields = $('format-fields')
  const before = fields.getBoundingClientRect().height
  for (const animation of fields.getAnimations()) animation.cancel()
  const formatsGroup = $('options').querySelector('.batch-advanced .seg')
  selectChoice(formatsGroup, formatsGroup.querySelector(`[data-value="${format}"]`))
  $('sample').hidden = format === 'wem'
  $('hardlink').hidden = format === 'wav'
  $('options').querySelector('summary').textContent = advancedLabel()
  $('go').textContent = `批量导出 · ${formats[format]} →`
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const after = fields.getBoundingClientRect().height
    fields.animate([{height:before+'px',opacity:.5,overflow:'clip'},{height:after+'px',opacity:1,overflow:'clip'}],
      {duration:180,easing:'cubic-bezier(.2,.75,.2,1)'})
  }
}

function syncButton() {
  if ($('go')) $('go').disabled = busy() || !range.selected.length || range.waiting || (state.action === 'export' && !state.output.trim())
}


function resultInfo(row) {
  const b = row.batch
  const r = row.relations
  const text = []
  if (b) text.push(`新增 ${b.written} · 复用 ${b.reused} · 不可用 ${b.unavailable}`)
  if (b?.merged) text.push(`已合并 ${b.merged} 个重复文件`)
  if (row.statuses?.skipped) text.push(`已跳过 ${row.statuses.skipped} 个无匹配来源，普通和经典分开统计`)
  if (row.shared_positions) text.push(`已跳过 ${row.shared_positions} 个共用位置`)
  if (row.lobby_positions) text.push(`选人音频 ${row.lobby_positions} 条`)
  if (r && (!row.lobby_positions || r.events || r.issues || r.missing_media)) text.push(`事件 ${r.events} · 关系未决 ${r.issues} · 缺媒体 ${r.missing_media}`)
  if (row.issue_counts && Object.keys(row.issue_counts).length) text.push(Object.entries(row.issue_counts).map(([id, n]) => `${issues[id] || id} ${n}`).join(' · '))
  if (row.multiple_sources) text.push(`同号多来源 ${row.multiple_sources}`)
  if (row.unavailable) text.push(`媒体不可用 ${row.unavailable}`)
  if (row.lobby_missing) text.push(`选人音频缺失 · ${row.lobby_missing}`)
  return text.map(t => `<div class="batch-hint">${esc(t)}</div>`).join('')
}

const sections = {
  relation_issues: '关系未决', missing_media: '缺失媒体', ownership_issues: '归属问题', unresolved: '来源未决',
  export_errors: '导出失败', archive_errors: '入库失败', files: '导出清单'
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
  dialog.onclose = () => retire(dialog)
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
      <div class="batch-hint">${esc(target || '准备任务')} ${total ? (phase === 'media' ? `· 媒体 ${completed}/${total}` : `· 来源 ${index}/${total}`) : ''}</div>` : ''}
    ${errors ? `<div class="batch-error">${esc(errors)}</div>` : ''}
    ${result?.totals ? resultInfo(result.totals) : ''}
    <div class="batch-line">
      ${task.status === 'running' ? '<button class="btn btn-sec btn-xs" data-b="cancel">取消任务</button>' : ''}
      ${result?.targets?.length ? '<button class="btn btn-sec btn-xs" data-b="results">逐项结果</button>' : ''}
      ${dest ? '<button class="btn btn-sec btn-xs" data-b="open">打开目录</button>' : ''}
      ${task.retryable ? `<button class="btn btn-sec btn-xs" data-b="retry-failed">仅重试失败项（${task.retryable.targets} 个来源${task.retryable.files ? ' · ' + task.retryable.files + (result.action === 'archive' ? ' 条原件' : ' 个文件') : ''}）</button>` : ''}
      ${['partial', 'failed', 'cancelled'].includes(task.status) ? '<button class="btn btn-sec btn-xs" data-b="retry">按原范围重试</button>' : ''}
    </div>
  </div>`
}

async function startTask() {
  if (busy() || range.waiting) return
  const mode = state.action
  const scope = ctx.source.scope
  const groups = range.selected
  const payload = {
    kind: 'batch', scope, targets: groups.flatMap(item => item.targets), ...filters()
  }
  payload.lobby &&= hasHero()
  payload.unique_only &&= hasHero()
  if (mode === 'export') {
    payload.output = state.output.trim()
    payload.format = state.format
    payload.sample_format = state.sample_format
    payload.group_type = !!state.group_type
    payload.group_event = !!state.group_event
    payload.separate = payload.group_event || (state.separate && hasHero())
    payload.organized = payload.output === ctx.settings.output
    payload.hardlink = !!state.hardlink && state.format !== 'wav'
    if (!payload.output) throw new Error('请选择导出目录')
  }
  const count = groups.length
  if (!count) throw new Error('本次没有可用目标')
  payload.action = mode
  payload.label = `${actions[mode]} · ${count} 个对象${payload.format ? ' · ' + formats[payload.format] : ''}`
  const owner = state
  if (!await confirmTask(payload, groups) || state !== owner) return
  const created = await ctx.start(payload)
  if (mode === 'export') {
    owner.output = ctx.settings.output
    renderDelivery()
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
      if (onlyLobby() && e.group === 'map') continue
      if (value === 'all' || e.group === value || (value === 'classic' && e.special)) selected.set(e.id, null)
    }
    state.preset = value
    state.tab = value === 'classic' ? 'selected' : value === 'clear' ? 'all' : value
    state.search = ''
    view.querySelector('[data-field=search]').value = ''
    renderList(true)
  } else if (b === 'tab') {
    if (state.tab === value) return
    state.tab = value
    renderList(true)
  } else if (b === 'toggle' || b === 'add' || b === 'remove') {
    // 先固定点击时实际可见的集合，避免“已选”页在修改选择时扩展到全部。
    const ids = b === 'toggle' ? [value] : range.visible.map(item => item.group[0].id)
    const adding = b === 'toggle' ? btn.checked : b === 'add'
    for (const id of ids) {
      if (adding && isSelected(id)) continue
      for (const entry of state.groups.get(id)) {
        if (adding) selected.set(entry.id, null)
        else selected.delete(entry.id)
      }
    }
    state.preset = ''
    renderList()
  } else if (b === 'recheck') {
    music.retry()
    renderList()
  } else if (b === 'skins') await chooseSkins(value)
  else if (b === 'paste') pasteTargets()
  else if (b === 'format') changeFormat(value)
  else if (b === 'filter' && state.filter !== value) {
    state.filter = value
    renderList(true)
  } else if (b === 'action' && state.action !== value) {
    state.action = value
    renderList()
    renderDelivery()
    updateTask(task)
  } else if (b === 'default-output') {
    state.output = ctx.settings.output
    renderDelivery()
    updateTask(task)
  } else if (b === 'output') {
    const owner = view
    const path = await ctx.pick('directory')
    if (path && owner === view) {
      state[b] = path
      renderDelivery()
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
