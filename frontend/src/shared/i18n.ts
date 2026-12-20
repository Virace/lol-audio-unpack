import { useSyncExternalStore } from 'react';

export type Language = 'zh' | 'en';
export type LanguagePreference = Language | 'auto';

// 客户端音频包名及用户输入不经过此匹配。浏览器可能只提供一种语言。
export function browserLanguage(): Language {
  if (typeof navigator === 'undefined') return 'en';
  const values = navigator.languages?.length ? navigator.languages : [navigator.language];
  for (const value of values) {
    const primary = value
      ?.trim()
      .split(/[-_.@]/, 1)[0]
      .toLowerCase();
    if (primary === 'zh' || primary === 'en') return primary;
  }
  return 'en';
}

function preference(value?: string): LanguagePreference {
  return value === 'zh' || value === 'en' ? value : 'auto';
}

const page = typeof document !== 'undefined' ? document.documentElement : undefined;
let mode = preference(page?.dataset.language);
let active = mode === 'auto' ? browserLanguage() : mode;
const listeners = new Set<() => void>();
const choices = new Set<() => void>();

export const language = (): Language => active;
export const languagePreference = (): LanguagePreference => mode;
export const uiLocale = () => (active === 'zh' ? 'zh-CN' : 'en-US');
export const t = (zh: string, en: string): string => (active === 'zh' ? zh : en);
export const formatNumber = (value: number) => value.toLocaleString(uiLocale());

function updateDocument() {
  if (!page) return;
  page.lang = active === 'zh' ? 'zh-CN' : 'en';
  page.dataset.language = mode;
  // 这两个挂载点的外壳属于 index.html，内部内容由各自的组件管理。
  const heading = document.getElementById('now-playing');
  if (heading) heading.textContent = t('当前试听', 'Now playing');
  document.getElementById('track-menu')?.setAttribute('aria-label', t('音频操作', 'Track actions'));
}

export function setLanguage(value: LanguagePreference): boolean {
  const previous = active;
  const previousMode = mode;
  mode = preference(value);
  active = mode === 'auto' ? browserLanguage() : mode;
  updateDocument();
  if (previousMode !== mode) for (const listener of choices) listener();
  if (previous === active) return false;
  for (const listener of listeners) listener();
  return true;
}

// 各挂载点独立订阅，只重绘文案，避免重新加载来源或重建播放器。
export function onLanguageChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function subscribePreference(listener: () => void) {
  choices.add(listener);
  return () => choices.delete(listener);
}

export function useLanguage() {
  return useSyncExternalStore(onLanguageChange, language);
}

export function useLanguagePreference() {
  return useSyncExternalStore(subscribePreference, languagePreference);
}

updateDocument();
