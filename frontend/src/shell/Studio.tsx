import { Icon } from '../shared/Icon';
import { t } from '../shared/i18n';
import { api, portraitUrl, toast } from '../shared/common';
import { artworkColor } from './palette';
import { settings as local, persist } from '../settings/preferences';

type Appearance = Pick<typeof local, 'theme' | 'color_mode' | 'adaptive_color'>;
export function Tools({ dense, save }: { dense: boolean; save: (patch: { dense: boolean }) => void }) {
  return (
    <>
      <button
        className="toolbar-icon"
        aria-label={t('紧凑列表', 'Compact list')}
        aria-pressed={dense}
        data-tip={dense ? t('切换标准行高', 'Use standard rows') : t('切换紧凑行高', 'Use compact rows')}
        onClick={() => {
          save({ dense: !dense });
          window.dispatchEvent(new Event('density'));
        }}
      >
        <Icon name={dense ? 'dense' : 'rows'} size={17} />
      </button>
      <button
        id="restore-layout"
        className="toolbar-icon"
        aria-label={t('恢复布局', 'Reset layout')}
        aria-controls="find batch"
        data-tip={t('恢复布局', 'Reset layout')}
        onClick={restoreLayout}
      >
        <Icon name="columns" size={17} />
      </button>
    </>
  );
}
function themeMode(settings: Appearance) {
  return settings.theme === 'hextech' ? 'hextech' : settings.color_mode;
}

// 迁移中或配置读取失败时也沿用首页带来的主题。
let mode = document.documentElement.dataset.startup ?? themeMode(local);
const systemDark = matchMedia('(prefers-color-scheme: dark)');
const favicon = document.querySelector<HTMLLinkElement>('link[rel="icon"]')!;
function applyTheme() {
  const theme = mode === 'auto' ? (systemDark.matches ? 'dark' : 'light') : mode;
  if (document.body.dataset.theme === theme) return;
  document.body.dataset.theme = theme;
  favicon.href = './orbit-' + theme + '-small.svg';
}
applyTheme();
systemDark.addEventListener('change', () => {
  if (mode === 'auto') applyTheme();
});

export function appearance(settings: Appearance) {
  mode = themeMode(settings);
  applyTheme();
  const adaptive = mode !== 'hextech' && settings.adaptive_color;
  if (adaptive !== useArtworkColor) {
    useArtworkColor = adaptive;
    updateAccent();
  }
}

const layout = document.body;
function restoreLayout() {
  layout.style.removeProperty('--left');
  layout.style.removeProperty('--right');
  persist({ left: null, right: null });
  toast(t('已恢复默认栏宽', 'Column widths reset'));
}

for (const side of ['left', 'right'] as const) {
  const min = side === 'left' ? 204 : 278,
    max = side === 'left' ? 315 : 395;
  const apply = (w: number) => layout.style.setProperty('--' + side, Math.max(min, Math.min(max, w)) + 'px');
  window.addEventListener('profile-loaded', () => {
    const stored = Number(local[side]);
    if (stored) apply(stored);
    else layout.style.removeProperty('--' + side);
  });
  document.addEventListener('pointerdown', (e) => {
    const handle = e.target;
    if (!(handle instanceof HTMLElement) || !handle.matches('.resize-' + side)) return;
    if (e.button !== 0) return;
    handle.setPointerCapture(e.pointerId);
    layout.classList.add('resizing');
    const grid = handle.parentElement!;
    const width = handle.getBoundingClientRect().x - grid.getBoundingClientRect().x + handle.offsetWidth / 2;
    const start = side === 'left' ? width : grid.clientWidth - width;
    handle.onpointermove = (move) => apply(start + (move.clientX - e.clientX) * (side === 'left' ? 1 : -1));
    handle.onlostpointercapture = () => {
      handle.onpointermove = null;
      layout.classList.remove('resizing');
      const value = layout.style.getPropertyValue('--' + side);
      if (value) persist({ [side]: parseFloat(value) });
    };
  });
  document.addEventListener('dblclick', (e) => {
    if (!(e.target instanceof HTMLElement) || !e.target.matches('.resize-' + side)) return;
    layout.style.removeProperty('--' + side);
    persist({ [side]: null });
  });
}

const cover = document.getElementById('cover')!;
type CoverScope = { champion: string; skin_ids?: number[] } | { map: number };
type Artwork = {
  key: string;
  signal: AbortSignal;
  portrait?: string;
  image: Promise<HTMLImageElement | null>;
  color?: Promise<ReturnType<typeof artworkColor>>;
};
let currentArt: Artwork | null = null;
let useArtworkColor = false;

async function sampleArtwork(art: Artwork) {
  // 原皮头像更突出英雄本身。没有可用头像时才回到原画，其他款式只取自己的原画。
  if (art.portrait) {
    try {
      const url = await portraitUrl(art.portrait);
      if (url && art === currentArt && !art.signal.aborted) {
        const icon = new Image();
        icon.src = url;
        await icon.decode();
        const color = artworkColor(icon);
        if (color) return color;
      }
    } catch {
      /* 头像解码失败时仍可用原画。 */
    }
  }
  const image = await art.image;
  return image && art === currentArt && !art.signal.aborted ? artworkColor(image) : null;
}

async function updateAccent() {
  const art = currentArt;
  let color = null;
  if (art && useArtworkColor) {
    // 同一张图的深浅色共用一次取样，切换预览不重复请求或解码。
    color = await (art.color ??= sampleArtwork(art));
    if (art !== currentArt || art.signal.aborted || !useArtworkColor) return;
  }
  document.body.style.setProperty('--art-color', color);
  document.body.classList.toggle('has-art-color', !!color);
}

// 只缓存压缩图。来源凭据包含资料包身份，版本变化后不复用旧图。
const artwork = new Map<string, Blob>();
async function loadCover(scope: CoverScope, key: string, signal: AbortSignal, stamp?: string) {
  let url = '';
  try {
    const blob = artwork.get(key) ?? (await api('cover', scope, signal));
    if (signal.aborted || !blob.size) return null;
    const image = new Image();
    url = URL.createObjectURL(blob);
    image.src = url;
    image.alt = '';
    if ('map' in scope) image.className = 'map-cover';
    await image.decode();
    if (signal.aborted) return null;
    if (stamp && blob.size <= 4 * 1024 * 1024) {
      artwork.delete(key);
      artwork.set(key, blob);
      if (artwork.size > 6) artwork.delete(artwork.keys().next().value!);
    }
    return image;
  } catch {
    return null;
  } finally {
    if (url) URL.revokeObjectURL(url);
  }
}

export async function showCover(scope: CoverScope | null, signal?: AbortSignal, stamp?: string) {
  const key = JSON.stringify([scope, stamp]);
  if (currentArt?.key === key && currentArt.signal === signal) return;
  const art =
    scope && signal
      ? {
          key,
          signal,
          portrait: 'champion' in scope && scope.skin_ids?.[0] === 0 ? scope.champion : undefined,
          image: loadCover(scope, key, signal, stamp),
        }
      : null;
  currentArt = art;
  updateAccent();
  const image = art && (await art.image);
  if (art !== currentArt || art?.signal.aborted) return;
  cover.hidden = !image;
  if (!image) return cover.replaceChildren();
  // 新图解码完成后覆盖旧图，交叠期间只保留最近两张。
  const previous = cover.lastElementChild;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) cover.replaceChildren(image);
  else {
    if (cover.firstElementChild !== previous) cover.firstElementChild?.remove();
    cover.append(image);
    const fade = image.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 185, easing: 'ease-out' });
    fade.onfinish = () => previous?.remove();
  }
}
