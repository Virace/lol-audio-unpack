import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { Button } from 'react-aria-components';
import { ChevronDown, SlidersHorizontal } from 'lucide-react';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { groups, subjects, tags, types, visibleEvent } from './catalog.js';
import { soundQuery } from './sound-query.js';
import './filters.css';

type Section = {
  group: string;
  tag: string;
  subjects: { kind: string; name: string }[];
};
type EventInfo = Section & {
  category: string;
  tracks: unknown[];
};
type Selection = {
  type: keyof typeof types;
  group: string;
  tag: string;
  subject: string;
  raw: string;
  division: string;
  hideShared: boolean;
  showEmpty: boolean;
  showFragments?: boolean;
};
type Model = Selection & {
  events: EventInfo[];
  tracks: Track[];
  lobbyTracks: Track[];
  view: string;
  q: string;
  numbers: number[];
  ordinary?: boolean;
  inherited?: boolean;
  hasBase?: boolean;
  noIndependent?: boolean;
  signal: AbortSignal;
};
type Context = { settings: { hide_base: boolean }; save(): void };
type Track = { fragment?: boolean; events: EventInfo[] };
type RowGroup = { section?: Section; list: Track[] };
type Match = { section: Section; list: Track[] };
type Option = [string, string];
type Props = {
  m: Model;
  raw: string[];
  branches: Map<string, Match[]>;
  families: Option[];
  hint: string;
  fragmentCount: number;
  apply: (next: Partial<Selection>) => void;
};

const sources: Option[] = [
  ['', '全部归属'],
  ['own', '仅单款使用'],
  ['shared', '多款共用'],
];
const roots = new WeakMap<HTMLElement, Root>();

// 普通滚轮也能浏览被挤出中栏的分类，触控板横滑和浏览器缩放沿用原生行为。
function scrollCategories(event: WheelEvent) {
  const strip = event.currentTarget as HTMLElement;
  if (event.ctrlKey || event.shiftKey || event.deltaX || !event.deltaY || strip.scrollWidth <= strip.clientWidth) return;
  const before = strip.scrollLeft;
  const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? strip.clientWidth : 1;
  strip.scrollLeft += event.deltaY * unit;
  if (strip.scrollLeft !== before) event.preventDefault();
}

function attachStrip(strip: HTMLDivElement | null) {
  if (!strip) return;
  strip.addEventListener('wheel', scrollCategories, { passive: false });
  return () => strip.removeEventListener('wheel', scrollCategories);
}

// 在列表构建前处理随来源、类型和共享范围改变而失效的筛选。关键字无结果时仍保留用户选择。
export function renderFilters(element: HTMLElement, model: Model, refresh: () => void, ctx: Context) {
  const raw = [...new Set(model.events.filter((e) => visibleEvent(model, e)).map((e) => e.category))].sort();
  if (!raw.includes(model.raw)) model.raw = '';
  const events = model.view === 'events';
  const kinds = events ? subjects(model) : new Map<string, Set<string>>();
  if (![...kinds].some(([kind, names]) => kind === model.subject || names.has(model.subject)))
    model.subject = '';
  const query = soundQuery(model);
  const music = model.type === 'MUS' || query.media.includes('MUS');
  const all: RowGroup[] = groups({ ...model, group: '', tag: '', subject: '', showFragments: true }, query);
  const matches = all.filter((hit): hit is Match => !!hit.section);
  const branches = new Map<string, Match[]>([['', matches]]);
  for (const hit of matches) {
    if (!branches.has(hit.section.group)) branches.set(hit.section.group, []);
    branches.get(hit.section.group)!.push(hit);
  }
  const showFamilies = events && (model.events.length || model.lobbyTracks.length) &&
    (!music || model.group || matches.some(({section}) => section.tag !== '音乐'));
  const families: Option[] =
    showFamilies ? [['', '全部'], ...(tags(matches, model.group, 'group') as Option[])] : [];
  let selected = all;
  if (events && model.subject) selected = groups({ ...model, showFragments: true }, query);
  else if (events && model.group) {
    const branch = branches.get(model.group) ?? [];
    selected = model.tag ? branch.filter(({ section }) => section.tag === model.tag) : branch;
  }
  const hint = [query.explanation];
  if (model.type !== 'ALL' && query.media.some((kind: string) => kind !== model.type)) {
    hint.push(`当前限定${types[model.type]}，可切回全部类型`);
  }
  let fragmentCount = 0;
  if (music || model.tracks.some(t => t.fragment)) {
    const positions = new Set(selected.flatMap(group => group.list));
    let orphaned = 0;
    for (const track of positions) {
      if (track.fragment) fragmentCount++;
      if (!track.events.length) orphaned++;
    }
    if (music && positions.size) {
      hint.push(`共 ${positions.size} 个音乐位置`);
      if (orphaned) hint.push(`${orphaned} 个位置未关联事件`);
    }
    if (fragmentCount && !model.showFragments) {
      selected = selected.flatMap(group => {
        if (!group.list.some(t => t.fragment)) return [group];
        const list = group.list.filter(t => !t.fragment);
        return list.length ? [{ ...group, list }] : [];
      });
    }
  }
  function apply(next: Partial<Selection>) {
    if (model.signal.aborted) return;
    if (next.group === '音乐' || next.tag === '音乐') {
      next = { type: 'MUS', group: '', tag: '', raw: '', subject: '' };
    }
    Object.assign(model, next);
    if (next.hideShared !== undefined && !model.ordinary && !model.inherited && !model.numbers.includes(0)) {
      ctx.settings.hide_base = next.hideShared;
      ctx.save();
    }
    refresh();
  }
  let root = roots.get(element);
  if (!root) {
    root = createRoot(element);
    roots.set(element, root);
  }
  root.render(<Filters m={model} raw={raw} branches={branches} families={families}
    hint={hint.filter(Boolean).join(' · ')} fragmentCount={fragmentCount} apply={apply} />);
  return selected;
}

function Options({
  title,
  values,
  selected,
  choose,
}: {
  title: string;
  values: Option[];
  selected: string;
  choose: (key: string) => void;
}) {
  return (
    <div className="facet-options" role="group" aria-label={title}>
      <span>{title}</span>
      <div>
        {values.map(([key, label]) => (
          <Button key={key} aria-pressed={key === selected} onPress={() => choose(key)}>
            {label}
          </Button>
        ))}
      </div>
    </div>
  );
}

function Filters({ m, raw, families, branches, hint, fragmentCount, apply }: Props) {
  const bar = useRef<HTMLDivElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const keyboardOpen = useRef(false);
  const opener = useRef<HTMLButtonElement | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const [panel, show] = useState<string | null>(null);
  const [pinned, pin] = useState(false);
  const [query, search] = useState('');
  const reduce = useReducedMotion();
  const division = m.numbers.length > 1;
  const shared = m.inherited || m.ordinary || m.hasBase;
  const empty = m.view === 'events' && m.type === 'ALL' && m.events.some((e) => !e.tracks.length);
  const scope = division || shared || empty;
  const scopeLabel = [
    division && m.division && sources.find(([k]) => k === m.division)?.[1],
    shared && m.hideShared && (m.inherited || m.ordinary ? '仅独立' : '隐藏共享'),
    empty && m.showEmpty && '含无媒体',
  ]
    .filter(Boolean)
    .join(' · ');
  const activeGroup = panel === m.group;
  const action = activeGroup ? m.tag : '';
  const who = activeGroup ? m.subject : '';
  const branch = panel === null ? [] : (branches.get(panel) ?? []);
  const actions = panel ? (tags(branch, action) as Option[]) : [];
  const names = new Map<string, Set<string>>();
  for (const { section } of branch) {
    if (action && section.tag !== action) continue;
    for (const { kind, name } of section.subjects) {
      if (!names.has(kind)) names.set(kind, new Set());
      names.get(kind)!.add(name);
    }
  }
  const open =
    panel === 'raw'
      ? raw.length > 1
      : panel === 'scope'
        ? scope
        : actions.length > 1 || names.size > 0 || !!action || !!who;
  const contains = (text: string) => text.toLowerCase().includes(query.trim().toLowerCase());
  const subjectsCount = [...names.values()].reduce((count, set) => count + set.size, 0);
  const cancel = () => window.clearTimeout(timer.current);
  function close() {
    cancel();
    keyboardOpen.current = false;
    show(null);
    pin(false);
    search('');
  }
  function hover(id: string) {
    cancel();
    if (!pinned)
      timer.current = window.setTimeout(() => {
        show(id);
        search('');
      }, 180);
  }
  function leave() {
    cancel();
    if (!pinned) timer.current = window.setTimeout(close, 220);
  }
  function toggle(id: string, button: HTMLButtonElement, keyboard: boolean) {
    cancel();
    if (pinned && id === panel) return close();
    keyboardOpen.current = keyboard;
    opener.current = button;
    pin(true);
    show(id);
    search('');
  }
  // 标签条可以横向滚动，浮层跟随当前按钮，始终留在中栏内。
  useLayoutEffect(() => {
    const host = bar.current;
    const box = popup.current;
    const trigger = host?.querySelector<HTMLButtonElement>('.facet-expand[aria-expanded=true]');
    if (!open || !host || !box || !trigger) return;
    const anchor = trigger.closest<HTMLElement>('.facet-pair') ?? trigger;
    const strip = anchor.parentElement!;
    opener.current = trigger;
    const position = () => {
      const bounds = host.getBoundingClientRect();
      const offset = anchor.getBoundingClientRect().left - bounds.left;
      box.style.left = Math.max(0, Math.min(offset, bounds.width - box.offsetWidth)) + 'px';
      box.style.setProperty('--facet-room', Math.max(0, window.innerHeight - bounds.bottom - 20) + 'px');
    };
    position();
    const observer = new ResizeObserver(position);
    observer.observe(host);
    observer.observe(box);
    strip.addEventListener('scroll', position);
    window.addEventListener('resize', position);
    return () => {
      observer.disconnect();
      strip.removeEventListener('scroll', position);
      window.removeEventListener('resize', position);
    };
  }, [open, panel, families]);
  useLayoutEffect(() => {
    if (keyboardOpen.current && pinned && open) {
      keyboardOpen.current = false;
      popup.current?.querySelector<HTMLElement>('input,button')?.focus({ preventScroll: true });
    }
  }, [pinned, open, panel]);
  useEffect(() => {
    close();
    return cancel;
  }, [m.signal, m.view, m.type]);
  useEffect(() => {
    if (!open) return;
    const outside = (e: Event) => {
      if (!bar.current?.contains(e.target as Node)) close();
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (bar.current?.contains(document.activeElement)) opener.current?.focus();
        close();
      }
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('focusin', outside);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('focusin', outside);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);

  if (!families.length && raw.length < 2 && !scope && !hint && !fragmentCount) return null;
  function expander(id: string, label: string, summary = '') {
    return (
      <Button
        className="facet-expand"
        aria-expanded={panel === id}
        aria-label={label}
        onHoverStart={summary ? () => hover(id) : undefined}
        onPress={(e) => toggle(id, e.target as HTMLButtonElement, e.pointerType === 'keyboard')}
      >
        {id === 'scope' && <SlidersHorizontal size={13} />}
        {summary && <span data-tip={summary}>{summary}</span>}
        <ChevronDown size={12} />
      </Button>
    );
  }
  function needle(label: string) {
    return (
      <input
        type="search"
        className="input"
        aria-label={label}
        placeholder={label}
        value={query}
        onFocus={() => {
          cancel();
          pin(true);
        }}
        onChange={(e) => search(e.target.value)}
      />
    );
  }
  return (
    <div
      className="facets"
      ref={bar}
      onMouseLeave={leave}
      onKeyDown={(e) => {
        if (['ArrowUp', 'ArrowDown', ' '].includes(e.key)) e.stopPropagation();
      }}
    >
      <div className="facet-strip" ref={attachStrip}>
        {families.map(([group, title]) => {
          const selected = group === m.group;
          const items = branches.get(group) ?? [];
          const more =
            (group && items.some(({ section }) => section.tag !== items[0].section.tag)) ||
            items.some(({ section }) => section.subjects.length) ||
            (selected && (m.tag || m.subject));
          const label = [group || '全部', selected && m.tag, selected && m.subject]
            .filter(Boolean)
            .join(' · ');
          return (
            <div
              key={group}
              aria-label={title}
              role="group"
              className="facet-pair"
              data-active={selected}
              onMouseEnter={() => {
                if (more) hover(group);
                else if (!pinned) close();
              }}
            >
              <Button
                aria-pressed={selected}
                onPress={() => {
                  close();
                  apply({ group, tag: '', subject: '' });
                }}
              >
                {label}
              </Button>
              {more && expander(group, '细分' + (group || '全部事件'))}
            </div>
          );
        })}
        {raw.length > 1 && expander('raw', '原始分类', m.raw || '原始分类')}
        {scope && expander('scope', '显示范围', scopeLabel || '范围')}
        {m.noIndependent && <small>无独立音频</small>}
      </div>
      {(hint || !!fragmentCount) && (
        <div className="facet-summary">
          {hint && <span title={hint}>{hint}</span>}
          {!!fragmentCount && (
            <Button aria-pressed={!!m.showFragments} onPress={() => apply({ showFragments: !m.showFragments })}>
              {m.showFragments ? '隐藏' : '展开'} {fragmentCount} 个预加载片段
            </Button>
          )}
        </div>
      )}
      <AnimatePresence>
        {open && (
          <motion.div
            ref={popup}
            className="facet-popover"
            onMouseEnter={cancel}
            initial={reduce ? false : { opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0, pointerEvents: 'auto' }}
            exit={{ opacity: 0, y: -3, pointerEvents: 'none' }}
            transition={{ duration: reduce ? 0 : 0.14, ease: 'easeOut' }}
          >
            <div className="facet-panel" key={panel}>
              {panel === 'raw' ? (
                <>
                  {raw.length > 8 && needle('搜索原始分类')}
                  <Options
                    title="原始分类"
                    selected={m.raw}
                    values={[['', '全部'], ...raw.filter(contains).map((v): Option => [v, v])]}
                    choose={(raw) => {
                      apply({ raw });
                      close();
                    }}
                  />
                </>
              ) : panel === 'scope' ? (
                <>
                  {division && (
                    <Options
                      title="皮肤归属"
                      selected={m.division}
                      values={sources}
                      choose={(division) => apply({ division })}
                    />
                  )}
                  {shared && (
                    <Options
                      title="共享音频"
                      selected={String(m.hideShared)}
                      values={[
                        ['false', '显示共享'],
                        ['true', m.inherited || m.ordinary ? '仅看独立音频' : '隐藏原皮共享'],
                      ]}
                      choose={(key) => apply({ hideShared: key === 'true' })}
                    />
                  )}
                  {empty && (
                    <Options
                      title="无媒体事件"
                      selected={String(m.showEmpty)}
                      values={[
                        ['false', '隐藏'],
                        ['true', '包含无媒体事件'],
                      ]}
                      choose={(key) => apply({ showEmpty: key === 'true' })}
                    />
                  )}
                </>
              ) : (
                <>
                  {(actions.length > 1 || action) && (
                    <Options
                      title={panel === '技能' ? '技能键位' : '动作'}
                      selected={action}
                      values={[['', '全部'], ...actions]}
                      choose={(tag) => {
                        search('');
                        apply({ group: panel!, tag, subject: '' });
                        if (!pinned && !branch.some(({ section }) => (!tag || section.tag === tag) && section.subjects.length))
                          close();
                      }}
                    />
                  )}
                  {(names.size > 0 || who) && (
                    <>
                      {subjectsCount > 14 && needle('搜索关联对象')}
                      <Options
                        title="关联对象"
                        selected={who}
                        values={[['', '全部'], ...[...names.keys()].map((k): Option => [k, '所有' + k])]}
                        choose={(subject) => {
                          apply({ group: panel!, tag: action, subject });
                          close();
                        }}
                      />
                      {[...names].map(([kind, items]) => (
                        <Options
                          key={kind}
                          title={kind}
                          selected={who}
                          values={[...items]
                            .filter(contains)
                            .sort((a, b) => a.localeCompare(b, 'zh-CN'))
                            .map((v) => [v, v])}
                          choose={(subject) => {
                            apply({ group: panel!, tag: action, subject });
                            close();
                          }}
                        />
                      ))}
                    </>
                  )}
                </>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
