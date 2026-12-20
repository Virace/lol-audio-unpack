import { Icon } from './Icon';
import { label } from './labels';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useOnline } from './http';
import { portraitUrl, portraitGeneration } from './portraits';

type Entry = {
  id?: string | number;
  name?: string;
  group?: string;
  number?: number;
  icon?: unknown;
  offline?: boolean;
};
const visible = new WeakMap<Element, () => void>();
const observer = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) {
    if (!isIntersecting) continue;
    observer.unobserve(target);
    visible.get(target)?.();
  }
});

// 只有可见的头像会请求本地资源。卸载、换源或复用同一行时忽略迟到结果。
function ImageSlot({
  name,
  fallback,
  className,
  size,
}: {
  name: string;
  fallback?: ReactNode;
  className?: string;
  size?: number;
}) {
  const node = useRef<HTMLSpanElement>(null);
  const [url, setUrl] = useState('');
  const connected = useOnline();
  useEffect(() => {
    if (!connected || url) return;
    const target = node.current!;
    let active = true;
    visible.set(target, async () => {
      const src = await portraitUrl(name);
      if (!active || !src) return;
      const image = new Image();
      image.src = src;
      try {
        await image.decode();
      } catch {
        return;
      }
      if (active) setUrl(src);
    });
    observer.observe(target);
    return () => {
      active = false;
      observer.unobserve(target);
      visible.delete(target);
    };
  }, [name, connected, url]);
  return (
    <span
      className={className}
      style={size ? { width: size, height: size } : undefined}
      ref={node}
      data-portrait={name}
    >
      {url ? <img alt="" src={url} /> : fallback}
    </span>
  );
}

export function Portrait({ entry, size = 28 }: { entry: Entry; size?: number }) {
  const style = { width: size, height: size };
  const prefix = entry.offline ? 'library:' : '';
  const generation = portraitGeneration();
  if (entry.group === 'map') {
    if (!entry.number)
      return (
        <span className="av common-icon" style={style}>
          <Icon name="layers" size={Math.round(size * 0.92)} />
        </span>
      );
    const key = prefix + 'map:' + entry.number;
    return (
      <span
        key={key + generation}
        className="av mode-icon"
        style={style}
        title={label('map_number') + ' ' + entry.number}
      >
        <ImageSlot name={key} fallback={<Icon name="map" size={Math.round(size * 0.75)} />} />
        <ImageSlot name={key + ':active'} />
      </span>
    );
  }
  const photo = entry.offline
    ? entry.group === 'champion' && entry.id
    : (entry.group === 'champion' && entry.number) || entry.icon;
  const key = prefix + (entry.group === 'item' ? 'item:' + entry.number : entry.id);
  const fallback = <Icon name={entry.group === 'item' ? 'item' : 'champion'} size={Math.round(size * 0.72)} />;
  return photo ? (
    <ImageSlot key={key + ':' + generation} name={key} fallback={fallback} className="av" size={size} />
  ) : (
    <span className="av" style={style}>
      {fallback}
    </span>
  );
}
