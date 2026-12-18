import { Icon } from '../shared/Icon';
import { copyText } from '../shared/dialog';
import type { EventInfo, Group, Track } from '../shared/track-types';
import { describeEvent } from './catalog';
import { groupSelection } from './sound-selection';

type Props = {
  head: Group;
  index: number;
  view: {
    chosen: ReadonlySet<string>;
    multi: boolean;
    onGroup: (tracks: Track[], event?: EventInfo) => void;
  };
};

export function GroupHeading({ head, index, view }: Props) {
  if (!head.section)
    return (
      <div className="event-head">
        <b title={head.heading}>{head.heading}</b>
        <span className="mono" title={head.detail}>
          {head.detail}
        </span>
        <small>{head.list.length} 条</small>
      </div>
    );
  const { e, section } = head;
  const note = e ? describeEvent(e) : '';
  // 只省去紧邻标签的同名首段，播放器、检索和收藏仍使用完整标题。
  const label = e ? e.label || e.category : section.tag;
  const tag = e ? e.tag : section.group;
  const [first, ...rest] = label.split(' · ');
  const repeated = first === tag;
  const heading = repeated ? rest.join(' · ') : label;
  const { selected, total } = groupSelection(head.list, view.chosen);
  return (
    <>
      <div className="event-head">
        <span className={repeated ? 'event-kind' : 'event-kind extra'}>{tag}</span>
        {heading && <b title={label}>{heading}</b>}
        <span className="event-name">
          {e?.name && (
            <>
              <span className="mono" title={e.name}>
                {e.name}
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-xs event-copy"
                aria-label={'复制事件名 ' + e.name}
                data-tip="复制事件名"
                onClick={() => copyText(e.name)}
              >
                <Icon name="copy" size={13} />
              </button>
            </>
          )}
        </span>
        {view.multi && e?.skins?.length ? (
          <small title={e.skins.join('、')}>
            皮肤 {e.skins.slice(0, 3).join('、')}
            {e.skins.length > 3 ? ' 等 ' + e.skins.length + ' 款' : ''}
          </small>
        ) : null}
        {total ? (
          <button
            className="btn btn-ghost btn-xs event-select"
            data-event={index}
            aria-label={`${selected === total ? '移除' : '勾选'}本组 ${total} 条，已选 ${selected} 条`}
            onClick={() => view.onGroup(head.list, e)}
            data-tip="勾选或移除此组内可用的声音"
          >
            {(selected === total || !selected) && <Icon name={selected ? 'check' : 'add'} size={12} />}
            <span>
              {selected && selected !== total ? selected + '/' : ''}
              {total} 条
            </span>
          </button>
        ) : (
          <small>无媒体</small>
        )}
      </div>
      {note && <div className="ctrl-note">{note}</div>}
    </>
  );
}
