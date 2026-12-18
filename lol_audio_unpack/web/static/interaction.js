const reveals = new WeakMap();
export function revealChange(element) {
  if (!element) return;
  reveals.get(element)?.cancel();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const animation = element.animate([{opacity:.65}, {opacity:1}],
    {duration:170, easing:'ease-out'});
  reveals.set(element, animation);
}

// 只移动选中底色。容器重新显示或改变尺寸时直接对齐，连续点击由 CSS 从当前位置接续。
function placeChoice(group, slide) {
  const active = group.querySelector(':scope > .active');
  if (!active?.offsetWidth) {
    group.classList.remove('has-choice','sliding');
    return;
  }
  const {offsetLeft:x, offsetTop:y, offsetWidth:width, offsetHeight:height} = active;
  group.classList.toggle('sliding', slide);
  group.style.setProperty('--choice-x', x+'px');
  group.style.setProperty('--choice-y', y+'px');
  group.style.setProperty('--choice-width', width+'px');
  group.style.setProperty('--choice-height', height+'px');
  group.classList.add('has-choice');
}

export function selectChoice(group, current, labelsChanged = false) {
  const first = !group.classList.contains('choice-strip');
  if (first) {
    group.classList.add('choice-strip');
    new ResizeObserver(() => {
      if (group.offsetWidth) requestAnimationFrame(() => placeChoice(group, false));
    }).observe(group);
  }
  if (!first && !labelsChanged && current?.classList.contains('active')) return;
  for (const button of group.children) {
    const active = button === current;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  }
  placeChoice(group, !first);
}

// 数量和选择变化时保留原按钮的焦点以及容器上正在滑动的底色。
export function updateSegments(group, options, current, attr, css = '') {
  if (group.children.length !== options.length ||
      options.some(([id], i) => group.children[i].dataset[attr] !== id)) {
    group.replaceChildren(...options.map(([id]) => {
      const button = document.createElement('button');
      button.className = css;
      button.dataset[attr] = id;
      return button;
    }));
  }
  let selected, labelsChanged = false;
  options.forEach(([id, label], i) => {
    const button = group.children[i];
    if (button.textContent !== label) {
      button.textContent = label;
      labelsChanged = true;
    }
    if (id === current) selected = button;
  });
  selectChoice(group, selected, labelsChanged);
}

// 原生滚动保留触控、键盘和滚轮。浮动滑块放在滚动容器外，不参与内容宽度计算。
export function overlayScroll(element) {
  const rail = document.createElement('div');
  rail.className = 'overlay-rail';
  rail.setAttribute('aria-hidden', 'true');
  const thumb = rail.appendChild(document.createElement('span'));
  element.after(rail);
  element.classList.add('overlay-scroll');
  let travel = 0, range = 0, frame = 0, fade;
  function update() {
    frame = 0;
    const height = element.clientHeight;
    range = element.scrollHeight - height;
    rail.hidden = !height || range <= 0;
    if (rail.hidden) return;
    const size = Math.min(height, Math.max(28, height * height / element.scrollHeight));
    travel = height - size;
    rail.style.cssText = 'top:'+element.offsetTop+'px;left:'+(element.offsetLeft+element.offsetWidth-9)+'px;height:'+height+'px';
    thumb.style.height = size+'px';
    thumb.style.transform = 'translateY('+(element.scrollTop * travel / range)+'px)';
  }
  function queue() {
    if (!frame) frame = requestAnimationFrame(update);
  }
  function scroll() {
    queue();
    rail.classList.add('scrolling');
    clearTimeout(fade);
    fade = setTimeout(()=>rail.classList.remove('scrolling'),650);
  }
  rail.onpointerdown = e => {
    if (e.button !== 0 || !travel) return;
    const offset = e.target===thumb ? e.clientY-thumb.getBoundingClientRect().top : thumb.offsetHeight/2;
    const top = rail.getBoundingClientRect().top;
    rail.setPointerCapture(e.pointerId);
    rail.classList.add('dragging');
    rail.onpointermove = move => { element.scrollTop = (move.clientY-top-offset) / travel * range; };
    rail.onpointermove(e);
  };
  rail.onlostpointercapture = () => {
    rail.classList.remove('dragging');
    rail.onpointermove = null;
  };
  rail.onwheel = e => { element.scrollTop += e.deltaY; e.preventDefault(); };
  const resize = new ResizeObserver(queue);
  resize.observe(element);
  // 观察内容高度，折叠详情、波形加载、虚拟列表高度变化时同步更新。
  for (const child of element.children) resize.observe(child);
  const changes = new MutationObserver(queue);
  if (!element.classList.contains('sound-scroll')) changes.observe(element,{childList:true});
  element.addEventListener('scroll',scroll,{passive:true});
  return () => {
    element.removeEventListener('scroll',scroll);
    resize.disconnect();
    changes.disconnect();
    cancelAnimationFrame(frame);
    clearTimeout(fade);
    rail.remove();
    element.classList.remove('overlay-scroll');
  };
}
for (const el of document.querySelectorAll('.right-scroll,#roster,#favorite-list')) overlayScroll(el);

const tooltip = document.createElement('div');
tooltip.id='control-tip';
tooltip.setAttribute('role','tooltip');
tooltip.popover='manual';
document.body.append(tooltip);
let target, timer;
const changed = new MutationObserver(paint);
function hide() {
  clearTimeout(timer);
  changed.disconnect();
  target=null;
  if (tooltip.matches(':popover-open')) tooltip.hidePopover();
}
function paint() {
  if (!target?.isConnected || !target.dataset.tip || !target.offsetWidth) return hide();
  tooltip.textContent = target.dataset.tip;
  if (!tooltip.matches(':popover-open')) tooltip.showPopover();
  const rect = target.getBoundingClientRect();
  const x = rect.left + (rect.width-tooltip.offsetWidth)/2;
  const y = rect.top-tooltip.offsetHeight-8;
  tooltip.style.left = Math.max(6,Math.min(innerWidth-tooltip.offsetWidth-6,x))+'px';
  tooltip.style.top = (y < 6 ? rect.bottom+8 : y)+'px';
  changed.observe(target,{attributes:true,attributeFilter:['data-tip']});
}
function requestTip(event) {
  const next = event.target.closest('[data-tip]');
  if (target===next) return;
  hide();
  if (!next || event.pointerType==='touch') return;
  target=next;
  timer=setTimeout(paint, event.type==='focusin'?0:170);
}
document.addEventListener('pointerover',requestTip);
document.addEventListener('focusin',e=>{ if(e.target.matches(':focus-visible')) requestTip(e); });
document.addEventListener('pointerout',e=>{ if(target && !target.contains(e.relatedTarget)) hide(); });
document.addEventListener('focusout',hide);
document.addEventListener('keydown',hide);
document.addEventListener('contextmenu',event=>{
  hide();
  if (!event.target.closest('textarea,input:not([type]),input:is([type=text],[type=search],[type=number])') &&
      !event.target.isContentEditable)
    event.preventDefault();
});
document.addEventListener('dragstart',event=>{ if (event.target.closest('img')) event.preventDefault(); });
document.addEventListener('scroll',e=>{
  if (target && e.target.contains?.(target)) hide();
},true);
document.addEventListener('close',hide,true);
window.addEventListener('blur',hide);
window.addEventListener('resize',hide);
