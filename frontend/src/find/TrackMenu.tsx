import { useLayoutEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { Icon, type IconName } from '../shared/Icon';
import { copyText } from '../shared/dialog';
import { t, useLanguage } from '../shared/i18n';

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

function TrackMenu({ options }: { options: Options }) {
  const lang = useLanguage();
  const { id, lobby, names, checked, favorite, playable, playing, loading } = options;
  const label = lobby ? t('英雄 ID', 'Champion ID') : t('媒体 ID', 'Media ID');
  useLayoutEffect(() => {
    const { x, y, target } = options;
    const rect = target.getBoundingClientRect();
    const keyboard = !x && !y;
    if (!menu.matches(':popover-open')) menu.showPopover();
    menu.style.left = Math.max(6, Math.min(keyboard ? rect.left : x, innerWidth - menu.offsetWidth - 6)) + 'px';
    menu.style.top = Math.max(6, Math.min(keyboard ? rect.bottom : y, innerHeight - menu.offsetHeight - 6)) + 'px';
    const items = [...menu.querySelectorAll<HTMLButtonElement>('button:enabled')];
    if (!menu.contains(document.activeElement)) items[0].focus({ preventScroll: true });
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
  }, [options, lang]);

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
            loading ? t('取消加载', 'Cancel loading') : playing ? t('暂停', 'Pause') : t('试听', 'Play'),
            options.play,
          )}
          {item(
            checked ? 'checked' : 'square',
            checked ? t('取消勾选', 'Deselect') : t('勾选此条', 'Select'),
            options.choose,
          )}
          {item(
            'heart',
            favorite ? t('取消收藏', 'Remove from favorites') : t('加入收藏', 'Add to favorites'),
            options.collect,
          )}
          {options.canExport &&
            !options.singleSave &&
            item(
              'bolt',
              options.quickCount > 1
                ? t(`快速导出 WAV（${options.quickCount} 条）`, `Quick export WAV (${options.quickCount})`)
                : t('快速导出 WAV', 'Quick export WAV'),
              options.quickWav,
            )}
          {item(
            'download',
            !options.canExport
              ? t('导出此条（请稍候）', 'Export (please wait)')
              : options.singleSave
                ? t('单条另存为…', 'Save this sound as…')
                : t('导出此条…', 'Export this sound…'),
            options.deliver,
          )}
          <hr />
        </>
      )}
      {item('copy', t('复制', 'Copy ') + label, () => copyText(String(id)))}
      {!!names.length &&
        item(
          'copy',
          names.length === 1
            ? t('复制原始事件名', 'Copy original event name')
            : t('复制关联事件名', 'Copy linked event names'),
          () => copyText(names.join('\n')),
        )}
    </>
  );
}

export function openTrackMenu(options: Options) {
  root.render(<TrackMenu options={options} />);
}
