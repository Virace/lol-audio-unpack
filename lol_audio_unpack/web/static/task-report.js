import {esc} from './common.js'
import {objectRows, statuses} from './task-view.js'

export function resultInfo(row) {
  const b = row.batch
  const r = row.relations
  const text = []
  if (b) text.push(`新增 ${b.written} · 复用 ${b.reused} · 失败 ${b.unavailable}`)
  if (b?.decoded) text.push(`WAV 解码 ${b.decoded} 次`)
  if (row.unstarted) text.push(`尚未开始处理 ${row.unstarted} 个来源`)
  if (row.statuses?.failed) text.push(`处理失败 ${row.statuses.failed} 个来源`)
  if (row.duplicate_positions) text.push(`已去掉 ${row.duplicate_positions} 个重复勾选`)
  if (b?.merged) text.push(`已合并 ${b.merged} 个重复结果`)
  if (b?.renamed) text.push(`${b.renamed} 个同名文件已换名保存`)
  if (row.statuses?.skipped) text.push(`已跳过 ${row.statuses.skipped} 个无匹配来源`)
  if (row.shared_positions) text.push(`已跳过 ${row.shared_positions} 个共用位置`)
  if (row.lobby_positions) text.push(`选人阶段 · ${row.lobby_positions} 个来源位置`)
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

export function mountReport(host, task, context) {
  const result = task.result
  host.innerHTML = `<div class="record-line"><b>逐项结果</b>
    <button type="button" class="btn btn-sec btn-xs" data-download>导出完整 JSON</button></div>
    <div class="batch-error" role="alert" data-error></div>
    <div class="record-results">
      ${objectRows(result.targets).map(group => `<details class="info-card" ${group.status === 'failed' ? 'open' : ''}>
        <summary>${esc(group.name)} · ${statuses[group.status]} · ${group.positions} 个来源位置</summary>
        ${group.entries.map(({row,index}) => `<section data-target="${index}">
        <b>${esc(row.mode || row.target)} · ${statuses[row.status]}</b>
        ${resultInfo(row)}
        ${row.reason || row.error ? `<div class="batch-error">${esc(row.error || row.reason)}</div>` : ''}
        ${row.export ? `<div class="batch-hint mono">${esc(row.export)}</div>` : ''}
        <div class="batch-pages">${Object.entries(row.details || {}).map(([field, count]) =>
          `<button class="fchip" data-section="${esc(field)}">${esc(sections[field] || field)} (${count})</button>`).join('')}</div>
        <div data-page></div>
        </section>`).join('')}
      </details>`).join('')}
    </div>`
  host.onclick = async e => {
    const button = e.target.closest('button')
    if (!button) return
    if (button.hasAttribute('data-download')) {
      button.disabled = true
      const error = host.querySelector('[data-error]')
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
}
