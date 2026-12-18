import { errorText } from '../shared/http';
import { api, toast } from '../shared/common';
import type { ExportFormat, SampleFormat } from '../delivery/formats';

type Preferences = {
  startup_source: string;
  last_source: string;
  ignore_revision: boolean;
  open_browser: boolean;
  hardlink: boolean;
  format: ExportFormat;
  sample_format: SampleFormat;
  open_after_export: boolean;
  theme: string;
  adaptive_color: boolean;
  dense: boolean;
  group_type: boolean;
  group_event: boolean;
  separate: boolean;
  hide_base: boolean;
  recent: boolean;
  region: boolean;
  save_visible: boolean;
  save_preview: boolean;
  volume: number;
  muted: boolean;
  device: string;
  left: number | null;
  right: number | null;
  mode: string;
  speed: number;
};

// 只将发生变化的偏好发给本机程序。输出目录、游戏客户端由 setup 单独管理。
const defaults: Preferences = {
  startup_source: 'game',
  last_source: 'game',
  ignore_revision: true,
  open_browser: false,
  hardlink: false,
  format: 'wav',
  open_after_export: false,
  theme: 'light',
  adaptive_color: true,
  dense: false,
  sample_format: 'pcm16',
  group_type: true,
  group_event: false,
  separate: false,
  hide_base: true,
  recent: false,
  region: false,
  save_visible: false,
  save_preview: false,
  volume: 0.2,
  muted: false,
  device: '',
  left: null,
  right: null,
  mode: 'once',
  speed: 1,
};
export const settings = { ...defaults, root: '', output: '', library: '' };
// 原始来源标签仍用于识别版本、收藏和重跑，只在显示时缩短数字版本。
export function versionLabel(label: string) {
  return settings.ignore_revision ? label?.replace(/(^| · )(\d+\.\d+)(?:\.\d+)+(?= · |$)/, '$1$2') : label;
}
let saved: Partial<Preferences> = { ...defaults };
let ready = false;
let queue = Promise.resolve();
export function loadSettings(values: Partial<Preferences>) {
  Object.assign(settings, defaults, values);
  saved = { ...defaults, ...values };
  ready = true;
}
export function persist(patch: Partial<Preferences> = {}) {
  Object.assign(settings, patch);
  if (!ready) return Promise.resolve();
  const changed = (Object.keys(defaults) as (keyof Preferences)[]).filter((key) => settings[key] !== saved[key]);
  const changes = Object.fromEntries(changed.map((key) => [key, settings[key]]));
  if (!Object.keys(changes).length) return queue;
  Object.assign(saved, changes);
  const request = queue.then(async () => {
    await api('profile-update', { settings: changes });
  });
  queue = request.catch((error) => {
    for (const key of changed) if (saved[key] === changes[key]) delete saved[key];
    toast(errorText(error, '本地设置未能保存 · '));
  });
  return request;
}
