import { formatNumber, t } from '../shared/i18n';
import { localizedError, type ErrorRecord } from '../shared/http';
import { label } from '../shared/labels';
import { sourceLabel } from '../shared/track-labels';
import type { ReportRow, TaskStatus, Totals } from './task-types';

type Group = { key: string; name: string; positions: number; entries: { row: ReportRow; index: number }[] };

export function objectRows(rows: ReportRow[]) {
  const groups = new Map<string, Group>();
  rows.forEach((row, index) => {
    const key = row.object_id || row.target;
    let group = groups.get(key);
    if (!group) {
      group = { key, name: sourceLabel(row.object_name || row.target), entries: [], positions: 0 };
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

const sections: Record<string, [string, string]> = {
  relation_issues: ['关系未决', 'Unresolved links'],
  missing_media: ['缺失媒体', 'Missing media'],
  ownership_issues: ['归属问题', 'Ownership issues'],
  unresolved: ['来源未决', 'Unresolved sources'],
  export_errors: ['导出失败', 'Export errors'],
  archive_errors: ['入库失败', 'Library errors'],
  files: ['导出清单', 'Exported files'],
};

const issues: Record<string, [string, string]> = {
  missing_target: ['目标缺失', 'Missing target'],
  missing_bank: ['音频库缺失', 'Missing soundbank'],
  missing_event: ['事件缺失', 'Missing event'],
  play_event: ['关联事件未决', 'Unresolved linked event'],
  empty_branch: ['分支为空', 'Empty branch'],
  unsupported_node: ['节点暂不支持', 'Unsupported node'],
  unsupported: ['暂不支持', 'Unsupported'],
  failed: ['解析失败', 'Parse error'],
  partial: ['部分未决', 'Partly unresolved'],
  missing: ['缺失', 'Missing'],
};

export function sectionLabel(field: string) {
  return Object.hasOwn(sections, field) ? t(...sections[field]) : field;
}

function issueLabel(id: string) {
  return Object.hasOwn(issues, id) ? t(...issues[id]) : id;
}

export function resultInfo(row: Totals) {
  const b = row.batch;
  const r = row.relations;
  const lines: string[] = [];
  const stat = (name: string, value: number) => name + ' ' + formatNumber(value);
  if (b)
    lines.push(
      [
        stat(t('新增', 'New'), b.written),
        stat(t('复用', 'Reused'), b.reused),
        stat(t('失败', 'Failed'), b.unavailable),
      ].join(' · '),
    );
  if (b?.decoded) lines.push(stat(t('WAV 解码次数', 'WAV decodes'), b.decoded));
  if (row.unstarted) lines.push(stat(t('未开始的来源', 'Sources not started'), row.unstarted));
  if (row.statuses?.failed) lines.push(stat(t('处理失败的来源', 'Failed sources'), row.statuses.failed));
  if (row.duplicate_positions)
    lines.push(stat(t('已去掉的重复勾选', 'Duplicate selections removed'), row.duplicate_positions));
  if (b?.merged) lines.push(stat(t('已合并的重复结果', 'Duplicates merged'), b.merged));
  if (b?.renamed) lines.push(stat(t('已换名保存的同名文件', 'Files renamed to avoid conflicts'), b.renamed));
  if (row.statuses?.skipped)
    lines.push(stat(t('已跳过的无匹配来源', 'Sources skipped without matches'), row.statuses.skipped));
  if (row.shared_positions)
    lines.push(stat(t('已跳过的共用位置', 'Shared locations skipped'), row.shared_positions));
  if (row.lobby_positions)
    lines.push(stat(t('选人阶段的来源位置', 'Champion select locations'), row.lobby_positions));
  if (r && (!row.lobby_positions || r.events || r.issues || r.missing_media))
    lines.push(
      [
        stat(t('事件', 'Events'), r.events),
        stat(sectionLabel('relation_issues'), r.issues),
        stat(t('缺媒体', 'Missing media'), r.missing_media),
      ].join(' · '),
    );
  if (row.issue_counts && Object.keys(row.issue_counts).length)
    lines.push(
      Object.entries(row.issue_counts)
        .map(([id, n]) => stat(issueLabel(id), n))
        .join(' · '),
    );
  if (row.multiple_sources) lines.push(stat(t('同号多来源', 'IDs with multiple sources'), row.multiple_sources));
  if (row.unavailable) lines.push(stat(t('媒体不可用', 'Unavailable media'), row.unavailable));
  const missing = row.lobby_missing_kinds ?? row.lobby_missing;
  if (missing?.length)
    lines.push(
      t('选人音频缺失 · ', 'Missing champion select audio · ') +
        missing.map((value) => label(value)).join(t('、', ', ')),
    );
  return lines;
}

export function recordTitle(record: unknown) {
  if (typeof record !== 'object' || record === null) return String(record);
  const { issue, id, name, file, source } = record as Record<string, unknown>;
  return (
    [
      issue && issueLabel(String(issue)),
      id != null && `ID ${id}`,
      name,
      file || source,
      localizedError(record as ErrorRecord),
    ]
      .filter(Boolean)
      .join(' · ') || t('查看记录', 'View record')
  );
}
