import { Icon } from '../shared/Icon';
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { CopyWarning } from '../tasks/TaskWarnings';
import { batchFormats as formats, batchSamples as samples } from '../delivery/formats';
import { versionLabel } from '../settings/preferences';
import {
  actions,
  filters,
  lobbyLabels,
  scopeHint,
  type BatchPayload,
  type Entry,
  type ObjectRange,
} from './batch-model';
import type { BatchRange } from './batch-range';

type DialogProps = {
  title: string;
  children: ReactNode;
  footer: ReactNode;
  apply: () => void;
  dismiss: () => void;
};

function Dialog({ title, children, footer, apply, dismiss }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog.querySelector('textarea')?.focus();
  }, []);
  function close() {
    const dialog = ref.current!;
    // 用户确认后立即处理，同一页面内等原生 dialog 的离场动画结束再卸载。
    if (dialog.returnValue === 'apply') apply();
    Promise.allSettled(dialog.getAnimations().map((animation) => animation.finished)).then(dismiss);
  }
  return (
    <dialog className="batch-skins" ref={ref} onClose={close}>
      <form method="dialog">
        <div className="modal-hd">
          <b>{title}</b>
          <button value="cancel" aria-label="关闭">
            <Icon name="close" />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        <div className="modal-ft">{footer}</div>
      </form>
    </dialog>
  );
}

function parseTargets(text: string, entries: Entry[]) {
  const found = new Set<string>();
  const problems: string[] = [];
  const tokens = new Set(text.split(/[\s，、,;；]+/).filter(Boolean));
  for (const token of tokens) {
    const [, prefix, raw] = token.match(/^(?:(map|hero|champion):)?(.*)$/i)!;
    const key = raw.toLowerCase();
    const matches = entries.filter((e) => {
      if (prefix && e.group !== (prefix.toLowerCase() === 'map' ? 'map' : 'champion')) return false;
      return (
        key === e.id.toLowerCase() ||
        (key !== '' && key === String(e.number ?? '')) ||
        (e.group === 'map' && key === e.id.slice(4))
      );
    });
    if (matches.length === 1) found.add(matches[0].id);
    else problems.push(token + '（' + (matches.length ? '编号有歧义' : '未找到') + '）');
  }
  return { found, problems, names: entries.filter((e) => found.has(e.id)).map((e) => e.name) };
}

export function PasteTargets({
  entries,
  add,
  dismiss,
}: {
  entries: Entry[];
  add: (ids: Set<string>) => void;
  dismiss: () => void;
}) {
  const [text, setText] = useState('');
  const { found, problems, names } = parseTargets(text, entries);
  const disabled = !found.size || !!problems.length;
  return (
    <Dialog
      title="按 ID 添加对象"
      dismiss={dismiss}
      apply={() => {
        if (!disabled) add(found);
      }}
      footer={
        <>
          <span className="batch-hint">保留已选皮肤范围</span>
          <button value="apply" className="btn btn-primary" disabled={disabled}>
            添加到已选
          </button>
        </>
      }
    >
      <span className="batch-hint">
        用空格、逗号或换行分隔。英雄编号和内部名只添加对应模式。编号重复时用 hero:11 或 map:11 区分。
      </span>
      <textarea
        className="input mono"
        rows={4}
        placeholder="Annie, Jade_Annie, map:11"
        aria-label="批量对象 ID"
        value={text}
        onChange={(event) => setText(event.currentTarget.value)}
      />
      <div data-review="" className={'batch-hint' + (problems.length ? ' batch-error' : '')}>
        {text && '匹配 ' + names.length + ' 项 · ' + names.join('、')}
        {!!problems.length && '\n请修正 ' + problems.join('、')}
      </div>
    </Dialog>
  );
}

function TargetSummary({ item: { group, targets }, lobby }: { item: ObjectRange; lobby: boolean }) {
  const modes =
    group.length < 2
      ? ''
      : targets.length > 1
        ? '含经典'
        : targets[0].id === group[0].id
          ? '仅普通模式'
          : '仅经典模式';
  const scope =
    group[0].group !== 'champion' || lobby ? '' : targets.some((t) => t.skins) ? '指定皮肤' : '全部皮肤';
  return (
    <details>
      <summary>{[group[0].name, modes, scope].filter(Boolean).join(' · ')}</summary>
      {targets.map(({ id, skins }) => {
        const entry = group.find((e) => e.id === id)!;
        const mode = group.length > 1 ? (entry.special ? '经典' : '普通') + ' · ' : '';
        const label =
          entry.group !== 'champion' || lobby ? '' : skins ? ' · 皮肤 ' + skins.join('、') : ' · 全部皮肤';
        return (
          <div key={id} className="batch-hint">
            {mode + id + label}
          </div>
        );
      })}
    </details>
  );
}

export type Confirmation = { payload: BatchPayload; range: BatchRange };
type ConfirmProps = Confirmation & {
  library: string;
  label: string;
  busy: boolean;
  submit: () => void;
  dismiss: () => void;
};
export function ConfirmTask({ payload, range, library, label, busy, submit, dismiss }: ConfirmProps) {
  const title = '确认' + actions[payload.action];
  const isExport = 'format' in payload;
  const filter = payload.filter;
  const lobby = filter === 'category';
  return (
    <Dialog
      title={title}
      dismiss={dismiss}
      apply={submit}
      footer={
        <>
          <b>共 {range.selected.length} 个对象</b>
          <button value="apply" data-submit-task="" className="btn btn-primary" disabled={busy}>
            {title}
          </button>
        </>
      }
    >
      <div>
        <b>{versionLabel(label)}</b>
      </div>
      {payload.action !== 'audit' && (
        <>
          <div>
            音频内容 ·{' '}
            {lobby
              ? '仅英雄选人阶段的' + lobbyLabels.all
              : filters[filter] + (payload.lobby ? ' · 含' + lobbyLabels[filter] : '')}
          </div>
          {range.hasHero && (
            <div className="batch-hint">{scopeHint(payload.unique_only, lobby, range.includesMap)}</div>
          )}
        </>
      )}
      {range.failures
        .filter((f) => f.checked)
        .map((f) => (
          <div key={f.id} className="batch-error">
            {f.id} 音乐读取失败，本次不处理 · {f.error}
          </div>
        ))}
      <div className="batch-targets">
        {range.selected.map((item) => (
          <TargetSummary key={item.group[0].id} item={item} lobby={lobby} />
        ))}
      </div>
      {isExport && (
        <>
          <div>
            {formats[payload.format]}
            {payload.format !== 'wem' && ' · ' + samples[payload.sample_format]}
            {payload.group_type && ' · 按类型'}
            {payload.group_event && ' · 按事件'}
            {!payload.separate && <div className="batch-hint">本次所选范围内，相同的成品只导出一份。</div>}
          </div>
          <CopyWarning options={payload} />
          <div>
            导出到<div className="mono">{payload.output}</div>
          </div>
        </>
      )}
      {payload.action === 'audit' ? (
        <div className="batch-hint">只检查对应关系，不写入媒体库或导出文件。</div>
      ) : (
        <>
          <div>
            {isExport ? '原件同时保留在媒体库' : '保存到媒体库'}
            <div className="mono">{library}</div>
          </div>
          <div className="batch-hint">
            {isExport && payload.hardlink
              ? '原始文件与库内原件须在同一卷，共用一份数据。原地修改会影响原件。WAV 单独保存。'
              : isExport
                ? '媒体库保留原件，导出文件另占空间。'
                : '相同内容只保存一份。可离线试听，之后按需导出。'}
          </div>
        </>
      )}
    </Dialog>
  );
}
