import { createRoot } from 'react-dom/client';
import { createPortal } from 'react-dom';
import { Icon } from '../shared/Icon';

type Props = {
  warning: string;
  summary: string;
  available: number;
  count: number;
  total: number;
  review: boolean;
  busy: boolean;
  checking: boolean;
  canUndo: boolean;
  onAll(checked: boolean): void;
  onReview(): void;
  onUndo(): void;
  onClear(): void;
  onReload(): void;
};

function SelectionBar({
  warning,
  summary,
  available,
  count,
  total,
  review,
  busy,
  checking,
  canUndo,
  onAll,
  onReview,
  onUndo,
  onClear,
  onReload,
}: Props) {
  const all = count > 0 && count === available;
  return (
    <>
      {warning && createPortal(warning, document.getElementById('warning')!)}
      <label className="line" hidden={review}>
        <input
          type="checkbox"
          id="select-results"
          checked={all}
          disabled={!available}
          title={'当前筛选结果中已选 ' + count + ' / ' + available + ' 条'}
          ref={(box) => {
            if (box) box.indeterminate = count > 0 && count < available;
          }}
          onChange={(e) => onAll(e.target.checked)}
        />
        <span id="select-label">{(all ? '取消' : '全选') + '结果' + (count ? ' · 已选 ' + count : '')}</span>
      </label>
      <span id="result-summary">
        {review ? <b>已选清单 · {total} 条</b> : summary}
        {!review && busy && <span id="media-loading" aria-label="正在关联事件" />}
      </span>
      <div className="selection-tools">
        <button
          className="btn btn-ghost btn-xs"
          id="chosen-only"
          aria-pressed={review}
          title={review ? '返回上一次的查找结果' : '查看跨英雄、皮肤和地图的完整已选清单'}
          disabled={!total && !review}
          onClick={onReview}
        >
          {review ? (
            <>
              <Icon name="back" size={14} /> 返回查找
            </>
          ) : (
            '仅看已选 ' + total
          )}
        </button>
        <button className="btn btn-ghost btn-xs" data-action="clear" disabled={!total} onClick={onClear}>
          清空全部
        </button>
        <button
          className="toolbar-icon"
          data-action="undo"
          aria-label="撤销选择"
          data-tip="撤销选择"
          disabled={!canUndo}
          onClick={onUndo}
        >
          <Icon name="undo" />
        </button>
        <button
          className={checking ? 'toolbar-icon checking' : 'toolbar-icon'}
          data-action="reload"
          aria-label="刷新"
          data-tip="检查当前来源是否变化，有变化时重新加载"
          hidden={review}
          disabled={busy || checking}
          onClick={onReload}
        >
          <Icon name="refresh" />
        </button>
      </div>
    </>
  );
}

const root = createRoot(document.getElementById('selection-bar')!);
export function renderSelectionBar(props: Props) {
  root.render(<SelectionBar {...props} />);
}
