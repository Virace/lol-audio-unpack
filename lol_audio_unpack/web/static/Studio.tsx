import { createRoot } from 'react-dom/client';
import { Button } from 'react-aria-components';
import { motion, useReducedMotion } from 'motion/react';
import { Sun, Diamond, PanelRightOpen, PanelRightClose, Rows3, Rows4, Undo2, RefreshCw } from 'lucide-react';
import { api } from './common.js';
import { settings as local, persist } from './preferences.js';

type Settings = { theme: string; dense: boolean; collapsed: boolean };
const toolbar = createRoot(document.getElementById('appearance')!);
function Tools({ light, settings, save }: { light: boolean; settings: Settings; save: () => void }) {
  const reduce = useReducedMotion();
  return (
    <>
      <div className="theme-switch" role="group" aria-label="外观">
        {['light', 'dark'].map((value, i) => (
          <Button
            key={value}
            onPress={() => {
              settings.theme = value;
              save();
            }}
            aria-pressed={light === (i === 0)}
          >
            {light === (i === 0) && (
              <motion.span
                className="theme-choice"
                layoutId="theme"
                transition={{ duration: reduce ? 0 : 0.18 }}
              />
            )}
            {i ? <Diamond size={14} /> : <Sun size={15} />}
            {i ? '海克斯' : '清爽'}
          </Button>
        ))}
      </div>
      <button
        className="toolbar-icon"
        aria-label="紧凑列表"
        aria-pressed={settings.dense}
        data-tip={settings.dense ? '切换标准行高' : '切换紧凑行高'}
        onClick={() => {
          settings.dense = !settings.dense;
          save();
          window.dispatchEvent(new Event('density'));
        }}
      >
        {settings.dense ? <Rows4 size={17} /> : <Rows3 size={17} />}
      </button>
      <button
        className="toolbar-icon"
        aria-label="显示试听栏"
        aria-pressed={!settings.collapsed}
        data-tip={settings.collapsed ? '展开试听栏' : '收起试听栏'}
        onClick={() => {
          settings.collapsed = !settings.collapsed;
          save();
        }}
      >
        {settings.collapsed ? <PanelRightOpen size={17} /> : <PanelRightClose size={17} />}
      </button>
    </>
  );
}
function applyTheme(theme: string) {
  const light = theme === 'light' || (theme === 'auto' && matchMedia('(prefers-color-scheme:light)').matches);
  document.body.classList.toggle('theme-light', light);
  return light;
}
// 迁移中或配置读取失败时也沿用首页带来的主题。
applyTheme(document.documentElement.dataset.startup ?? local.theme);

export function appearance(settings: Settings, save: () => void) {
  const light = applyTheme(settings.theme);
  document.body.classList.toggle('dense', settings.dense);
  document.body.classList.toggle('collapsed', settings.collapsed);
  toolbar.render(<Tools light={light} settings={settings} save={save} />);
}
createRoot(document.querySelector('[data-action="undo"]')!).render(<Undo2 size={16} />);
createRoot(document.querySelector('[data-action="reload"]')!).render(<RefreshCw size={16} />);

const layout = document.getElementById('find')!;
for (const side of ['left', 'right'] as const) {
  const handle = document.getElementById('resize-' + side)!;
  const min = side === 'left' ? 204 : 278,
    max = side === 'left' ? 315 : 395;
  const apply = (w: number) => layout.style.setProperty('--' + side, Math.max(min, Math.min(max, w)) + 'px');
  window.addEventListener('profile-loaded',()=>{
    const stored = Number(local[side]);
    if (stored) apply(stored);
  });
  handle.onpointerdown = (e) => {
    if (e.button !== 0) return;
    handle.setPointerCapture(e.pointerId);
    layout.classList.add('resizing');
    const width = layout.querySelector('.col-' + side)!.clientWidth;
    handle.onpointermove = (move) => apply(width + (move.clientX - e.clientX) * (side === 'left' ? 1 : -1));
    handle.onlostpointercapture = () => {
      handle.onpointermove = null;
      layout.classList.remove('resizing');
      persist({ [side]: layout.querySelector<HTMLElement>('.col-' + side)!.offsetWidth });
    };
  };
  handle.ondblclick = () => {
    layout.style.removeProperty('--' + side);
    persist({ [side]: null });
  };
}

const cover = document.getElementById('cover')!;
let coverRevision = 0;
let displayedArt = '';
// 只缓存压缩图。来源凭据包含资料包身份，版本变化后不复用旧图。
const artwork = new Map<string, Blob>();
export async function showCover(scope: object | null, signal?: AbortSignal, stamp?: string) {
  const revision = ++coverRevision;
  const art = scope ? JSON.stringify([scope,stamp]) : '';
  if (art && displayedArt === art && cover.firstChild) return;
  displayedArt = '';
  function clear() {
    cover.hidden = true;
    cover.replaceChildren();
    layout.style.removeProperty('--hue');
    layout.style.removeProperty('--ink-hue');
  }
  if (!scope || !signal) return clear();
  cover.hidden = false;
  let url = '';
  try {
    const blob = artwork.get(art) ?? await api('cover', scope, signal);
    if (signal.aborted || revision !== coverRevision) return;
    const image = new Image();
    url = URL.createObjectURL(blob);
    image.src = url;
    image.alt = '';
    await image.decode();
    if (signal.aborted || revision !== coverRevision) return;
    if (stamp && blob.size <= 4 * 1024 * 1024) {
      artwork.delete(art);
      artwork.set(art,blob);
      if (artwork.size>6) artwork.delete(artwork.keys().next().value!);
    }
    layout.style.removeProperty('--hue');
    layout.style.removeProperty('--ink-hue');
    // 只提取原画的主色相，文字与控件的亮度由主题控制。
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 12;
    const ctx = canvas.getContext('2d')!;
    ctx.drawImage(image, 0, 0, 12, 12);
    const pixels = ctx.getImageData(0, 0, 12, 12).data;
    let x = 0,
      y = 0;
    for (let i = 0; i < pixels.length; i += 4) {
      const [r, g, b] = pixels.slice(i, i + 3);
      x += 2 * r - g - b;
      y += Math.sqrt(3) * (g - b);
    }
    const hue = ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
    // 环境光沿用原画色相，按钮避开与白色图标对比不足的高亮色。
    if (Math.hypot(x, y) > 1400) {
      layout.style.setProperty('--hue', String(hue));
      if (hue >= 196 && hue <= 335) layout.style.setProperty('--ink-hue', String(hue));
    }
    // 新图解码完成后覆盖旧图，交叠期间只保留最近两张。
    const previous = cover.lastElementChild;
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) cover.replaceChildren(image);
    else {
      if (cover.firstElementChild !== previous) cover.firstElementChild?.remove();
      cover.append(image);
      const fade = image.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 185, easing: 'ease-out' });
      fade.onfinish = () => previous?.remove();
    }
    displayedArt = art;
    cover.hidden = false;
  } catch {
    /* 可选原画缺失时保留完整的声音操作。 */
    if (!signal.aborted && revision === coverRevision) clear();
  } finally {
    if (url) URL.revokeObjectURL(url);
  }
}
