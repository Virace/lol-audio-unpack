export const $ = id => document.getElementById(id);
export function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[ch]);
}

let noticeTimer;
export function toast(text, folder) {
  const el = $('notice');
  el.textContent = text;
  if (folder) {
    const open=document.createElement("button");
    open.textContent="打开所在文件夹";
    open.onclick=folder;
    el.append(open);
  }
  el.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => el.hidden = true, 4200);
}

export async function api(route, data={}, signal) {
  let response;
  try {
    response = await fetch('/api/' + route, {
      method: 'POST', signal, body: JSON.stringify(data),
      headers: {'Content-Type':'application/json', 'X-Workbench':'1'}
    });
    $('offline').hidden = true;
  } catch (err) {
    if (err.name === 'AbortError') throw err;
    $('offline').hidden = false;
    throw new Error('无法联系本机服务');
  }
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.error || '本机服务无法完成请求');
  }
  if (route === 'cover' || route === 'portrait' || route === 'item-icon') return response.blob();
  return response.json();
}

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
  if (entry.group === 'map') {
    if (!entry.number) return `<span class="av common-icon" style="${style}">
      <svg viewBox="0 0 24 24" width="92%" height="92%" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true">
        <path d="M12 2 22 7 12 12 2 7Z" fill="currentColor" fill-opacity=".18"/>
        <path d="m2 11 10 5 10-5M2 15l10 5 10-5" stroke-linecap="round"/>
      </svg></span>`;
    const key = entry.id;
    return `<span class="av mode-icon" style="${style}">
      <span data-portrait="${esc(key)}">${portraitContent(key, entry.number)}</span>
      <span data-portrait="${esc(key)}:active">${portraitContent(key+':active', '')}</span>
    </span>`;
  }
  const photo = (entry.group === 'champion' && entry.number) || entry.icon;
  const key = entry.group==='item' ? 'item:'+entry.number : entry.id;
  return `<span class="av" style="${style}" ${photo ? `data-portrait="${esc(key)}"` : ''}>${portraitContent(photo ? key : null, entry.name?.[0])}</span>`;
}

// 名单、中栏和原皮配色共用同一份请求，切换客户端时统一释放。
export function portraitUrl(key) {
  if (!images.has(key)) {
    const [kind, id, state='default'] = key.split(':');
    let request;
    if (kind === 'map') request = api('portrait', {...currentScope,map:Number(id),state});
    else if (kind === 'item') request = api('item-icon', {...currentScope,id:Number(id)});
    else request = api('portrait', {...currentScope,champion:key});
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
