import './controls.css';

// 支持 ::picker 的浏览器由 select 管理焦点、选中值和顶层浮窗。
// 旧浏览器同样保留 select 本体，只在展开时根据当前选项绘制替代列表。
if (!CSS.supports('(appearance: base-select) and selector(::picker(select))')) {
  installPicker();
}

function installPicker() {
  const selector = 'select.input:not([multiple]):not(:disabled)';
  let owner,
    menu,
    index,
    prefix = '',
    lastKey = 0;
  const observe = new MutationObserver(close);

  function close() {
    if (!owner) return;
    observe.disconnect();
    owner.removeAttribute('aria-expanded');
    owner.removeAttribute('aria-activedescendant');
    owner.removeAttribute('aria-controls');
    menu.remove();
    owner = menu = null;
    prefix = '';
  }

  function focusOption(next) {
    const item = menu.children[next];
    if (!item || item.getAttribute('aria-disabled') === 'true') return;
    menu.children[index]?.classList.remove('pointed');
    index = next;
    owner.setAttribute('aria-activedescendant', item.id);
    item.classList.add('pointed');
    item.scrollIntoView({ block: 'nearest' });
  }

  function move(start, delta, match = '') {
    const items = menu.children;
    for (let step = 0; step < items.length; step++) {
      const next = (start + step * delta + items.length) % items.length;
      const item = items[next];
      if (item.getAttribute('aria-disabled') !== 'true' && item.textContent.toLowerCase().startsWith(match))
        return focusOption(next);
    }
  }

  function commit(next) {
    const select = owner;
    if (!select.options[next] || select.options[next].matches(':disabled')) return;
    close();
    if (select.disabled || select.selectedIndex === next) return;
    select.selectedIndex = next;
    // 批量面板委托 input，设置和导出对话框监听 change。
    select.dispatchEvent(new Event('input', { bubbles: true }));
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function open(select) {
    if (owner === select) return close();
    close();
    if (!select.options.length) return;
    owner = select;
    owner.focus({ preventScroll: true });
    const rect = select.getBoundingClientRect();
    const below = innerHeight - rect.bottom;
    const above = below < 220 && rect.top > below;
    menu = document.createElement('div');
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
    if (menu.showPopover) menu.popover = 'manual';
    host.append(menu);
    menu.showPopover?.();
    menu.style.minWidth = rect.width + 'px';
    menu.style.maxHeight = Math.min(300, (above ? rect.top : below) - 12) + 'px';
    menu.style.left = Math.max(6, Math.min(rect.left, innerWidth - menu.offsetWidth - 6)) + 'px';
    menu.style[above ? 'bottom' : 'top'] = (above ? innerHeight - rect.top : rect.bottom) + 5 + 'px';
    select.setAttribute('aria-expanded', 'true');
    select.setAttribute('aria-controls', menu.id);
    index = -1;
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
    if (event.target.matches(selector)) event.preventDefault();
  });
  document.addEventListener('click', (event) => {
    if (!event.target.matches(selector)) return;
    event.preventDefault();
    open(event.target);
  });
  document.addEventListener(
    'pointerdown',
    (event) => {
      if (owner && event.target !== owner && !menu.contains(event.target)) close();
    },
    true,
  );
  document.addEventListener('focusout', (event) => {
    if (owner === event.target) close();
  });
  document.addEventListener(
    'close',
    (event) => {
      if (owner && event.target.contains(owner)) close();
    },
    true,
  );
  document.addEventListener(
    'scroll',
    (event) => {
      if (owner && event.target !== menu && event.target.contains(owner)) close();
    },
    true,
  );
  window.addEventListener('blur', close);
  window.addEventListener('resize', close);

  document.addEventListener(
    'keydown',
    (event) => {
      if (!event.target.matches(selector) || event.ctrlKey || event.metaKey) return;
      const key = event.key;
      if (!owner) {
        if (!['Enter', ' ', 'F4', 'ArrowDown', 'ArrowUp'].includes(key)) return;
        open(event.target);
      } else if (key === 'Tab') {
        return close();
      } else if (key === 'Escape' || key === 'F4' || (event.altKey && key === 'ArrowUp')) close();
      else if (key === 'Enter' || key === ' ') commit(index);
      else if (key === 'ArrowDown') move(index + 1, 1);
      else if (key === 'ArrowUp') move(index - 1, -1);
      else if (key === 'Home') move(0, 1);
      else if (key === 'End') move(menu.children.length - 1, -1);
      else if (key.length === 1 && !event.altKey) {
        prefix = (event.timeStamp - lastKey > 600 ? '' : prefix) + key.toLowerCase();
        lastKey = event.timeStamp;
        move(index + 1, 1, prefix);
      } else return;
      event.preventDefault();
      event.stopPropagation();
    },
    true,
  );
}
