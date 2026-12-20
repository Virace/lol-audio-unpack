import { settings, persist } from '../settings/preferences';
import { t } from '../shared/i18n';

// 弹窗可保留上次切换失败的原因，换语言时不必再请求设备权限。
class OutputError extends Error {
  constructor(private readonly describe: () => string) {
    super();
  }
  override get message() {
    return this.describe();
  }
}

export function defaultOutputOnly() {
  return t('当前浏览器只支持系统默认输出', 'This browser can only use the system default output.');
}

let player: HTMLAudioElement | null = null;
let switching = Promise.resolve();

// 浏览器按源分配输出设备标识。切换失败时不在其他设备上开始播放。
async function route(audio: HTMLAudioElement, id: string) {
  if ((audio.sinkId || '') === id) return;
  if (!audio.setSinkId) throw new OutputError(defaultOutputOnly);
  try {
    await audio.setSinkId(id);
  } catch {
    throw new OutputError(() =>
      t(
        '无法切换到所选输出，请在设置中检查授权或重新选择设备',
        'Could not switch audio outputs. Check browser permissions or choose another device in Settings.',
      ),
    );
  }
}

// 同一播放器串行切换设备。失败交给发起方处理，不阻塞用户重新选择。
function enqueue(action: () => Promise<void>) {
  const operation = switching.then(action);
  switching = operation.catch(() => {});
  return operation;
}

export function chooseOutput(id: string) {
  return enqueue(async () => {
    await route(player || new Audio(), id);
    await persist({ device: id });
  });
}

export function connectOutput(audio: HTMLAudioElement) {
  player = audio;
  return enqueue(async () => {
    if (player === audio) await route(audio, settings.device);
  });
}

export function disconnectOutput(audio: HTMLAudioElement) {
  if (player === audio) player = null;
}
