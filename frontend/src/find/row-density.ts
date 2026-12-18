type Geometry = { top: number; height: number };

const lines = (box: HTMLElement) => Array.from(box.querySelectorAll<HTMLElement>('.virtual-line'));

// 切换样式后行内容已是新高度，虚拟列表还保留上一次测量的高度和位置。
export function measureLines(box: HTMLElement, items: { index: number; size: number }[]) {
  const sizes = new Map(items.map(({ index, size }) => [index, size]));
  const before = new Map<number, Geometry>();
  for (const el of lines(box)) {
    const index = Number(el.dataset.index);
    const height = sizes.get(index);
    if (height) before.set(index, { top: el.getBoundingClientRect().top, height });
  }
  return before;
}

export function animateDensity(box: HTMLElement, before: Map<number, Geometry>) {
  const timing = { duration: 170, easing: 'ease-out' };
  const animations: Animation[] = [];
  const after = lines(box).map((el) => ({ el, rect: el.getBoundingClientRect() }));
  for (const { el, rect } of after) {
    const old = before.get(Number(el.dataset.index));
    if (!old || !rect.height) continue;
    const dy = old.top - rect.top;
    if (dy) animations.push(el.animate([{ translate: '0 ' + dy + 'px' }, { translate: 'none' }], timing));

    // 第一条声音的顶部可能完全不动。内层高度和外边距反向变化，让内容居中过渡，
    // 同时保持虚拟列表测量的外层高度不变，避免每一帧触发滚动位置校正。
    const row = el.firstElementChild;
    if (row?.classList.contains('sound-row') && old.height !== rect.height) {
      animations.push(
        row.animate(
          [
            { minHeight: old.height + 'px', marginBottom: rect.height - old.height + 'px' },
            { minHeight: rect.height + 'px', marginBottom: '0px' },
          ],
          timing,
        ),
      );
    }
  }
  return animations;
}
