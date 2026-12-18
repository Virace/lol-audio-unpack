type SearchMode = 'find' | 'favorites';
export type Mode = SearchMode | 'batch' | 'welcome';

// 进入批量页后，播放队列仍属于上一次检索的来源。页面显隐只负责展示。
export let mode: Mode = 'welcome';
export let searchMode: SearchMode = 'find';

export function changePage(next: Exclude<Mode, 'welcome'>) {
  mode = next;
  if (next !== 'batch') searchMode = next;
}
