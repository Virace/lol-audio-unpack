import { api, ServiceDisconnected } from './http';
let generation = 0;
export const portraitGeneration = () => generation;
let currentScope: { client: string; locale?: string } | undefined;
const images = new Map<string, Promise<string | null>>();

export function clearLibraryPortraits() {
  generation++;
  for (const [key, pending] of images) {
    if (!key.startsWith('library:')) continue;
    pending.then((url) => {
      if (url) URL.revokeObjectURL(url);
    });
    images.delete(key);
  }
}

export function setPortraitSource(source: { scope: NonNullable<typeof currentScope> }) {
  images.forEach((p) =>
    p.then((url) => {
      if (url) URL.revokeObjectURL(url);
    }),
  );
  images.clear();
  generation++;
  currentScope = source.scope;
}

// 名单、中栏和原皮配色共用同一份请求，切换客户端时统一释放。
export function portraitUrl(key: string) {
  if (!images.has(key)) {
    const offline = key.startsWith('library:');
    const scope = offline ? { offline: true } : currentScope;
    const name = offline ? key.slice('library:'.length) : key;
    const [kind, id, state = 'default'] = name.split(':');
    let request: Promise<Blob>;
    if (kind === 'map') request = api('portrait', { ...scope, map: Number(id), state });
    else if (!offline && kind === 'item') request = api('item-icon', { ...scope, id: Number(id) });
    else request = api('portrait', { ...scope, champion: name });
    const pending = request
      .then((blob) => (blob.size ? URL.createObjectURL(blob) : null))
      .catch((error) => {
        // 断连不代表头像缺失。旧来源的迟到响应也不能移除换源后的请求。
        if (error instanceof ServiceDisconnected && images.get(key) === pending) images.delete(key);
        return null;
      });
    images.set(key, pending);
  }
  return images.get(key)!;
}
