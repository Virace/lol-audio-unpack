import { useLayoutEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { Icon, type IconName } from '../shared/Icon';
import { toast } from '../shared/common';

type Options = {
  x: number;
  y: number;
  target: HTMLElement;
  id: number;
  lobby: boolean;
  names: string[];
  checked: boolean;
  favorite: boolean;
  playable: boolean;
  playing: boolean;
  loading: boolean;
  canExport: boolean;
  singleSave: boolean;
  quickCount: number;
  quickWav: () => void;
  play: () => void;
  choose: () => void;
  collect: () => void;
  deliver: () => void;
};

const menu = document.getElementById('track-menu')!;
const root = createRoot(menu);
const close = () => {
  if (menu.matches(':popover-open')) menu.hidePopover();
};
menu.ontoggle = () => {
  if (!menu.matches(':popover-open')) root.render(null);
};

async function copy(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    toast('已复制到剪贴板');
  } catch {
    toast('无法复制，请检查浏览器的剪贴板权限');
  }
}

function TrackMenu({ options }: { options: Options }) {
  const { id, lobby, names, checked, favorite, playable, playing, loading } = options;
  const label = lobby ? '英雄 ID' : '媒体 ID';
  useLayoutEffect(() => {
    const { x, y, target } = options;
    const rect = target.getBoundingClientRect();
    const keyboard = !x && !y;
    menu.showPopover();
    menu.style.left = Math.max(6, Math.min(keyboard ? rect.left : x, innerWidth - menu.offsetWidth - 6)) + 'px';
    menu.style.top = Math.max(6, Math.min(keyboard ? rect.bottom : y, innerHeight - menu.offsetHeight - 6)) + 'px';
    const items = [...menu.querySelectorAll<HTMLButtonElement>('button:enabled')];
    items[0].focus({ preventScroll: true });
    const keydown = (event: KeyboardEvent) => {
      event.stopPropagation();
      const index = items.indexOf(document.activeElement as HTMLButtonElement);
      switch (event.key) {
        case 'ArrowDown':
          items[(index + 1) % items.length].focus();
          break;
        case 'ArrowUp':
          items.at(index - 1)?.focus();
          break;
        case 'Home':
          items[0].focus();
          break;
        case 'End':
          items.at(-1)?.focus();
          break;
        case 'Tab':
          close();
          return;
        case 'Escape':
          close();
          break;
        default:
          return;
      }
      event.preventDefault();
    };
    const scroll = (event: Event) => {
      if (event.target instanceof Node && event.target.contains(target)) close();
    };
    menu.addEventListener('keydown', keydown);
    document.addEventListener('scroll', scroll, true);
    window.addEventListener('resize', close);
    window.addEventListener('blur', close);
    return () => {
      menu.removeEventListener('keydown', keydown);
      document.removeEventListener('scroll', scroll, true);
      window.removeEventListener('resize', close);
      window.removeEventListener('blur', close);
    };
  }, [options]);

  function item(icon: IconName, name: string, action: () => void) {
    return (
      <button
        disabled={action === options.deliver && !options.canExport}
        role="menuitem"
        tabIndex={-1}
        onClick={() => {
          close();
          action();
        }}
      >
        <Icon name={icon} filled={icon === 'heart' ? favorite : undefined} />
        {name}
      </button>
    );
  }
  return (
    <>
      <small>
        {label} · {id}
      </small>
      {playable && (
        <>
          {item(
            loading ? 'stop' : playing ? 'pause' : 'play',
            loading ? '取消加载' : playing ? '暂停' : '试听',
            options.play,
          )}
          {item(checked ? 'checked' : 'square', checked ? '取消勾选' : '勾选此条', options.choose)}
          {item('heart', favorite ? '取消收藏' : '加入收藏', options.collect)}
          {options.canExport &&
            !options.singleSave &&
            item(
              'bolt',
              options.quickCount > 1 ? `快速导出 WAV（${options.quickCount} 条）` : '快速导出 WAV',
              options.quickWav,
            )}
          {item(
            'download',
            !options.canExport ? '导出此条（请稍候）' : options.singleSave ? '单条另存为…' : '导出此条…',
            options.deliver,
          )}
          <hr />
        </>
      )}
      {item('copy', '复制' + label, () => copy(String(id)))}
      {!!names.length &&
        item('music', names.length === 1 ? '复制原始事件名' : '复制关联事件名', () => copy(names.join('\n')))}
    </>
  );
}

export function openTrackMenu(options: Options) {
  root.render(<TrackMenu options={options} />);
}
