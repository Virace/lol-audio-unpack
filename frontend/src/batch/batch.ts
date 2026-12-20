import type { BatchPage } from './BatchPanel';
import type { Task } from '../tasks/task-types';
import { createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { BatchPanel } from './BatchPanel';
import { loadDraft } from './batch-model';
import { batchMusic } from './batch-matches';
import { active } from '../tasks/task-view';

let root: Root | undefined;
let page: BatchPage | undefined;
let saved: BatchPage['selection'];
let lifetime: AbortController | undefined;
let finishTimer: number | undefined;

// 切页保留当前来源的选择与已查音乐。网络、窗口回调和定时器只属于当前挂载。
export function leaveBatch() {
  lifetime?.abort();
  saved?.music.stop();
  clearTimeout(finishTimer);
  page = undefined;
  root?.unmount();
  root = undefined;
}

function render() {
  if (page) root?.render(createElement(BatchPanel, page));
}

function musicChanged() {
  if (!page) return;
  page.musicRevision++;
  render();
}

export function mountBatch(host: HTMLElement, ctx: BatchPage['ctx']) {
  leaveBatch();
  const { source } = ctx;
  if (source) {
    const draft = loadDraft(source, ctx.settings, saved?.draft);
    const music =
      saved?.source === source && saved.draft.key === draft.key
        ? saved.music
        : batchMusic(ctx.api, source, musicChanged);
    saved = { source, draft, music };
  }
  lifetime = new AbortController();
  page = {
    ctx,
    task: ctx.task,
    signal: lifetime.signal,
    selection: source ? saved : undefined,
    musicRevision: 0,
    history: !source,
    showHistory,
    closeHistory,
    refreshKey: 0,
  };
  root = createRoot(host);
  render();
}

/** @param {Task | null | undefined} task */
export function updateTask(task?: Task | null) {
  if (!page) return;
  page.task = task;
  if (active(task)) page.finished = undefined;
  render();
}

/**
 * 批量页只短暂反馈完成状态，详情和重试留在任务记录。
 */
export function batchFinished(message: () => string, open?: (() => void) | null) {
  if (!page || page.history) return;
  clearTimeout(finishTimer);
  page.finished = { message, open };
  render();
  finishTimer = window.setTimeout(() => {
    if (!page) return;
    page.finished = undefined;
    render();
  }, 5500);
}

export function showHistory() {
  if (!page || page.history) return;
  page.history = true;
  page.finished = undefined;
  render();
}

export function refreshHistory() {
  if (!page?.history) return;
  page.refreshKey++;
  render();
}

function closeHistory() {
  if (!page?.history || !page.selection) return;
  page.history = false;
  render();
  document.getElementById('batch-history-link')?.focus({ preventScroll: true });
}
