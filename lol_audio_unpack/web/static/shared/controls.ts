import './controls.css';
import { controlPaths, iconStroke } from './Icon';

// 原生控件无法直接放入 React 子节点。每个轮廓只生成一次本地蒙版，随当前文档释放。
// 兼容模式的 select 只能使用背景图，描边须在 SVG 里指定。
for (const name of Object.keys(controlPaths) as (keyof typeof controlPaths)[]) {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#8190a8" stroke-width="${iconStroke(name, 12)}" stroke-linecap="round" stroke-linejoin="round"><path d="${controlPaths[name]}"/></svg>`;
  const url = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
  document.documentElement.style.setProperty('--icon-' + name, `url("${url}")`);
}

// 支持 ::picker 的浏览器由 select 管理焦点、选中值和顶层浮窗。
// 旧浏览器同样保留 select 本体，只在展开时根据当前选项绘制替代列表。
if (!CSS.supports('(appearance: base-select) and selector(::picker(select))')) {
  installPicker();
}

function installPicker() {
  function isPicker(target: EventTarget | null): target is HTMLSelectElement {
    return target instanceof HTMLSelectElement && target.matches('select.input:not([multiple]):not(:disabled)');
  }

  // 下拉框和当前选项只在展开期间有效，关闭后不保留旧表单的引用。
  let picker: { owner: HTMLSelectElement; menu: HTMLDivElement; index: number } | undefined;
  let prefix = '',
    lastKey = 0;
  const observe = new MutationObserver(close);

  function close() {
    if (!picker) return;
    const { owner, menu } = picker;
    observe.disconnect();
    owner.removeAttribute('aria-expanded');
    owner.removeAttribute('aria-activedescendant');
    owner.removeAttribute('aria-controls');
    menu.remove();
    picker = undefined;
    prefix = '';
  }

  function focusOption(next: number) {
    if (!picker) return;
    const { owner, menu, index } = picker;
    const item = menu.children[next];
    if (!item || item.getAttribute('aria-disabled') === 'true') return;
    menu.children[index]?.classList.remove('pointed');
    picker.index = next;
    owner.setAttribute('aria-activedescendant', item.id);
    item.classList.add('pointed');
    item.scrollIntoView({ block: 'nearest' });
  }

  function move(start: number, delta: number, match = '') {
    if (!picker) return;
    const items = picker.menu.children;
    for (let step = 0; step < items.length; step++) {
      const next = (((start + step * delta) % items.length) + items.length) % items.length;
      const item = items[next];
      if (item.getAttribute('aria-disabled') !== 'true' && item.textContent.toLowerCase().startsWith(match))
        return focusOption(next);
    }
  }

  function commit(next: number) {
    if (!picker) return;
    const select = picker.owner;
    if (!select.options[next] || select.options[next].matches(':disabled')) return;
    close();
    if (select.disabled || select.selectedIndex === next) return;
    select.selectedIndex = next;
    // 保持受控选择器和其他订阅者都能收到选项变化。
    select.dispatchEvent(new Event('input', { bubbles: true }));
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function open(select: HTMLSelectElement) {
    if (picker?.owner === select) return close();
    close();
    if (!select.options.length) return;
    select.focus({ preventScroll: true });
    const rect = select.getBoundingClientRect();
    const below = innerHeight - rect.bottom;
    const above = below < 220 && rect.top > below;
    const menu = document.createElement('div');
    picker = { owner: select, menu, index: -1 };
    menu.className = 'control-menu';
    menu.id = 'select-options';
    menu.setAttribute('role', 'listbox');
    menu.onmousedown = (event) => event.preventDefault();
    for (const option of select.options) {
      const row = document.createElement('div');
      row.id = 'select-option-' + option.index;
      row.textContent = option.label;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(option.selected));
      row.setAttribute('aria-disabled', String(option.matches(':disabled')));
      row.onpointermove = () => focusOption(option.index);
      row.onclick = () => commit(option.index);
      menu.append(row);
    }
    // 放进所属 dialog，避免被模态层拦截或在关闭后残留。
    const host = select.closest('dialog') || document.body;
    if (typeof menu.showPopover === 'function') menu.popover = 'manual';
    host.append(menu);
    menu.showPopover?.();
    menu.style.minWidth = rect.width + 'px';
    menu.style.maxHeight = Math.min(300, (above ? rect.top : below) - 12) + 'px';
    menu.style.left = Math.max(6, Math.min(rect.left, innerWidth - menu.offsetWidth - 6)) + 'px';
    menu.style[above ? 'bottom' : 'top'] = (above ? innerHeight - rect.top : rect.bottom) + 5 + 'px';
    select.setAttribute('aria-expanded', 'true');
    select.setAttribute('aria-controls', menu.id);
    move(Math.max(0, select.selectedIndex), 1);
    observe.observe(select, {
      attributes: true,
      childList: true,
      subtree: true,
      characterData: true,
      attributeFilter: ['disabled', 'selected', 'label', 'value'],
    });
  }

  document.addEventListener('mousedown', (event) => {
    if (isPicker(event.target)) event.preventDefault();
  });
  document.addEventListener('click', (event) => {
    if (!isPicker(event.target)) return;
    event.preventDefault();
    open(event.target);
  });
  document.addEventListener(
    'pointerdown',
    (event) => {
      if (
        picker &&
        event.target instanceof Node &&
        event.target !== picker.owner &&
        !picker.menu.contains(event.target)
      )
        close();
    },
    true,
  );
  document.addEventListener('focusout', (event) => {
    if (picker?.owner === event.target) close();
  });
  document.addEventListener(
    'close',
    (event) => {
      if (picker && event.target instanceof Node && event.target.contains(picker.owner)) close();
    },
    true,
  );
  document.addEventListener(
    'scroll',
    (event) => {
      if (
        picker &&
        event.target instanceof Node &&
        event.target !== picker.menu &&
        event.target.contains(picker.owner)
      )
        close();
    },
    true,
  );
  window.addEventListener('blur', close);
  window.addEventListener('resize', close);

  document.addEventListener(
    'keydown',
    (event) => {
      if (!isPicker(event.target) || event.ctrlKey || event.metaKey) return;
      const key = event.key;
      if (!picker) {
        if (!['Enter', ' ', 'F4', 'ArrowDown', 'ArrowUp'].includes(key)) return;
        open(event.target);
      } else if (key === 'Tab') {
        return close();
      } else if (key === 'Escape' || key === 'F4' || (event.altKey && key === 'ArrowUp')) close();
      else if (key === 'Enter' || key === ' ') commit(picker.index);
      else if (key === 'ArrowDown') move(picker.index + 1, 1);
      else if (key === 'ArrowUp') move(picker.index - 1, -1);
      else if (key === 'Home') move(0, 1);
      else if (key === 'End') move(picker.menu.children.length - 1, -1);
      else if (key.length === 1 && !event.altKey) {
        prefix = (event.timeStamp - lastKey > 600 ? '' : prefix) + key.toLowerCase();
        lastKey = event.timeStamp;
        move(picker.index + 1, 1, prefix);
      } else return;
      event.preventDefault();
      event.stopPropagation();
    },
    true,
  );
}
