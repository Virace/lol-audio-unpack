import type { ReportRow, TaskStatus, Totals } from './task-types';

type Group = { key: string; name: string; positions: number; entries: { row: ReportRow; index: number }[] };

export function objectRows(rows: ReportRow[]) {
  const groups = new Map<string, Group>();
  rows.forEach((row, index) => {
    const key = row.object_id || row.target;
    let group = groups.get(key);
    if (!group) {
      group = { key, name: row.object_name || row.target, entries: [], positions: 0 };
      groups.set(key, group);
    }
    group.entries.push({ row, index });
    group.positions += row.positions || 0;
  });
  return [...groups.values()].map((group) => ({ ...group, status: groupStatus(group) }));
}

function groupStatus(group: Group): TaskStatus {
  const states = new Set(group.entries.map((e) => e.row.status));
  if (states.size > 1) states.delete('skipped');
  return states.has('cancelled') ? 'cancelled' : states.size > 1 ? 'partial' : [...states][0];
}

export function resultInfo(row: Totals) {
  const b = row.batch;
  const r = row.relations;
  const text: string[] = [];
  if (b) text.push(`新增 ${b.written} · 复用 ${b.reused} · 失败 ${b.unavailable}`);
  if (b?.decoded) text.push(`WAV 解码 ${b.decoded} 次`);
  if (row.unstarted) text.push(`尚未开始处理 ${row.unstarted} 个来源`);
  if (row.statuses?.failed) text.push(`处理失败 ${row.statuses.failed} 个来源`);
  if (row.duplicate_positions) text.push(`已去掉 ${row.duplicate_positions} 个重复勾选`);
  if (b?.merged) text.push(`已合并 ${b.merged} 个重复结果`);
  if (b?.renamed) text.push(`${b.renamed} 个同名文件已换名保存`);
  if (row.statuses?.skipped) text.push(`已跳过 ${row.statuses.skipped} 个无匹配来源`);
  if (row.shared_positions) text.push(`已跳过 ${row.shared_positions} 个共用位置`);
  if (row.lobby_positions) text.push(`选人阶段 · ${row.lobby_positions} 个来源位置`);
  if (r && (!row.lobby_positions || r.events || r.issues || r.missing_media))
    text.push(`事件 ${r.events} · 关系未决 ${r.issues} · 缺媒体 ${r.missing_media}`);
  if (row.issue_counts && Object.keys(row.issue_counts).length)
    text.push(
      Object.entries(row.issue_counts)
        .map(([id, n]) => `${issues[id] || id} ${n}`)
        .join(' · '),
    );
  if (row.multiple_sources) text.push(`同号多来源 ${row.multiple_sources}`);
  if (row.unavailable) text.push(`媒体不可用 ${row.unavailable}`);
  if (row.lobby_missing) text.push(`选人音频缺失 · ${row.lobby_missing}`);
  return text;
}

export const sections: Record<string, string> = {
  relation_issues: '关系未决',
  missing_media: '缺失媒体',
  ownership_issues: '归属问题',
  unresolved: '来源未决',
  export_errors: '导出失败',
  archive_errors: '入库失败',
  files: '导出清单',
};

const issues: Record<string, string> = {
  missing_target: '目标缺失',
  missing_bank: '音频库缺失',
  missing_event: '事件缺失',
  play_event: '关联事件未决',
  empty_branch: '分支为空',
  unsupported_node: '节点暂不支持',
  unsupported: '暂不支持',
  failed: '解析失败',
  partial: '部分未决',
  missing: '缺失',
};

export function recordTitle(record: unknown) {
  if (typeof record !== 'object' || record === null) return String(record);
  const { issue, id, name, file, source, error } = record as Record<string, unknown>;
  return (
    [issues[String(issue)] || issue, id != null && `ID ${id}`, name, file || source, error]
      .filter(Boolean)
      .join(' · ') || '查看记录'
  );
}
