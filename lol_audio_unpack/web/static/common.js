export const $ = id => document.getElementById(id);
export function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[ch]);
}

export function copyNumber(container, number) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'btn btn-ghost btn-xs';
  button.textContent = '复制编号';
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(number);
      button.textContent = '已复制';
    } catch {
      container.style.userSelect = 'text';
      button.textContent = '请手动复制';
    }
  };
  container.append(button);
}

let noticeTimer;
export function toast(text, folder) {
  const el = $('notice');
  el.textContent = text;
  const number = String(text).match(/ · 编号 ([0-9a-f]{12})$/)?.[1];
  if (folder) {
    const open=document.createElement("button");
    open.textContent="打开所在文件夹";
    open.onclick=folder;
    el.append(open);
  } else if (number) copyNumber(el, number);
  el.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => el.hidden = true, number ? 10000 : 4200);
}

function connection(connected) {
  const warning = $('offline');
  if (warning.hidden === connected) return;
  warning.hidden = connected;
  window.dispatchEvent(new CustomEvent('workbench-connection', {detail:{connected}}));
}

function failure(message, status, number) {
  const error = new Error(message + (number ? ' · 编号 ' + number : ''));
  error.status = status;
  error.requestId = number;
  return error;
}

export async function api(route, data={}, signal) {
  const body = JSON.stringify(data);
  let response;
  try {
    response = await fetch('/api/' + route, {
      method: 'POST', signal, body,
      headers: {'Content-Type':'application/json', 'X-Workbench':'1'}
    });
  } catch (err) {
    if (err.name === 'AbortError' || signal?.aborted) throw err;
    connection(false);
    throw failure('无法联系本机服务，请确认启动窗口仍在运行，然后重新连接', 0);
  }
  connection(true);
  const number = response.headers.get('X-Request-ID');
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw failure(detail.error || '本机服务无法完成请求，请检查诊断日志', response.status,
      detail.request_id || number);
  }
  try {
    if (route === 'cover' || route === 'portrait' || route === 'item-icon') return await response.blob();
    return await response.json();
  } catch (err) {
    if (err.name === 'AbortError' || signal?.aborted) throw err;
    if (err.name === 'TypeError') connection(false);
    throw failure('本机服务返回的数据不完整，请重新连接并核对任务状态', 0, number);
  }
}

// 错误对象可能包含用户输入、文件名和路径，仅回传脚本位置，不上报原始堆栈。
let lastReport = 0, lastResize = 0;
async function pageError(event) {
  const error = event.error || event.reason;
  // 浏览器会把未能在本帧送达的尺寸通知作为无栈 ErrorEvent 派发，下一帧继续。
  const resize = !error && (event.message === 'ResizeObserver loop completed with undelivered notifications.' ||
    event.message === 'ResizeObserver loop limit exceeded');
  const now = Date.now();
  if (error?.name === 'AbortError' || now - (resize ? lastResize : lastReport) < 1500) return;
  if (resize) lastResize = now;
  else lastReport = now;
  if (error?.requestId || error?.status === 0) return problem(error);
  const message = '工作台页面发生错误，请刷新后核对任务状态';
  try {
    const frames = String(error?.stack || '').match(/[\w-]+\.js:\d+:\d+/g)?.slice(0,10) || [];
    if (!frames.length && event.filename) {
      frames.push(event.filename.split('/').pop() + ':' + event.lineno + ':' + event.colno);
    }
    const result = await api('page-error', {
      kind:event.type === 'error' ? 'error' : 'promise', frames,
      page:$('batch').hidden ? ($('favorites').hidden ? 'find' : 'favorites') : 'batch',
      name:resize ? 'ResizeObserverLoop' : error?.name || (error ? 'Error' : 'BrowserError')
    });
    if (!resize) problem(failure(message, 0, result.request_id));
  } catch {
    if (!resize) problem(new Error(message));
  }
}
window.addEventListener('error', pageError);
window.addEventListener('unhandledrejection', pageError);

export function modal(title, body, footer='') {
  const dialog = $('dialog');
  dialog.innerHTML = `<header class="modal-hd"><b>${esc(title)}</b>
    <button class="btn btn-ghost btn-sm" aria-label="关闭" id="close">✕</button></header>
    <section class="modal-body">${body}</section><div class="error" role="alert" id="problem" hidden></div>
    ${footer ? `<footer class="modal-ft">${footer}</footer>` : ''}`;
  $('close').onclick = () => dialog.close();
  if (!dialog.open) dialog.showModal();
  return dialog;
}

export function problem(error) {
  if (!$('dialog').open) return toast(error.message);
  $('problem').textContent = error.message;
  if (error.requestId) copyNumber($('problem'), error.requestId);
  $('problem').hidden = false;
}

export function field(label, id, value, hint='') {
  return `<label class="field" for="${id}">${label}
    <span class="line"><input id="${id}" class="input" placeholder="${esc(hint)}" value="${esc(value)}">
    <button class="btn btn-sec" data-pick="${id}">浏览…</button></span></label>`;
}

let currentScope;
const images = new Map();
const decoded = new Map();
export function clearLibraryPortraits() {
  for (const [key, pending] of images) {
    if (!key.startsWith('library:')) continue;
    pending.then(url => { if (url) URL.revokeObjectURL(url); });
    images.delete(key);
    decoded.delete(key);
  }
}

export function setPortraitSource(source) {
  images.forEach(p => p.then(url => { if (url) URL.revokeObjectURL(url); }));
  images.clear();
  decoded.clear();
  currentScope = source.scope;
}

function portraitContent(key, fallback) {
  const url = decoded.get(key);
  return url ? `<img alt="" src="${url}">` : esc(fallback);
}

export function avatar(entry, size=28) {
  const style = `width:${size}px;height:${size}px`;
  const prefix = entry.offline ? 'library:' : '';
  if (entry.group === 'map') {
    if (!entry.number) return `<span class="av common-icon" style="${style}">
      <svg viewBox="0 0 24 24" width="92%" height="92%" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true">
        <path d="M12 2 22 7 12 12 2 7Z" fill="currentColor" fill-opacity=".18"/>
        <path d="m2 11 10 5 10-5M2 15l10 5 10-5" stroke-linecap="round"/>
      </svg></span>`;
    const key = prefix+'map:'+entry.number;
    return `<span class="av mode-icon" style="${style}">
      <span data-portrait="${esc(key)}">${portraitContent(key, entry.number)}</span>
      <span data-portrait="${esc(key)}:active">${portraitContent(key+':active', '')}</span>
    </span>`;
  }
  const photo = entry.offline ? entry.group==='champion' && entry.id :
    (entry.group==='champion' && entry.number) || entry.icon;
  const key = prefix+(entry.group==='item' ? 'item:'+entry.number : entry.id);
  return `<span class="av" style="${style}" ${photo ? `data-portrait="${esc(key)}"` : ''}>${portraitContent(photo ? key : null, entry.name?.[0])}</span>`;
}

// 名单、中栏和原皮配色共用同一份请求，切换客户端时统一释放。
export function portraitUrl(key) {
  if (!images.has(key)) {
    const offline = key.startsWith('library:');
    const scope = offline ? {offline:true} : currentScope;
    const name = offline ? key.slice('library:'.length) : key;
    const [kind, id, state='default'] = name.split(':');
    let request;
    if (kind === 'map') request = api('portrait', {...scope,map:Number(id),state});
    else if (!offline && kind === 'item') request = api('item-icon', {...scope,id:Number(id)});
    else request = api('portrait', {...scope,champion:name});
    images.set(key, request.then(blob => blob.size ? URL.createObjectURL(blob) : null).catch(() => null));
  }
  return images.get(key);
}

// 仅请求进入视口的头像。离线库不借其他客户端的资料。
const portraits = new IntersectionObserver(entries => {
  for (const {target, isIntersecting} of entries) {
    if (!isIntersecting) continue;
    portraits.unobserve(target);
    const key = target.dataset.portrait;
    const pending = portraitUrl(key);
    pending.then(async url => {
      if (!url || !target.isConnected || images.get(key)!==pending) return;
      const img = new Image();
      img.alt = '';
      img.src = url;
      try { await img.decode(); } catch { return; }
      if (!target.isConnected || images.get(key)!==pending) return;
      decoded.set(key,url);
      target.replaceChildren(img);
    });
  }
});
export function observePortraits() {
  portraits.disconnect();
  for (const el of document.querySelectorAll('[data-portrait]:not(:has(img))')) portraits.observe(el);
}
