import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Button } from 'react-aria-components';
import { Icon } from '../shared/Icon';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { tags } from './catalog';
import { t } from '../shared/i18n';
import { label, subjectName } from '../shared/labels';
import { Options, scopeOptions, ScopeOptions, RelatedOptions } from './FilterOptions';
import './filters.css';

import type { filterResults, Selection, Option } from './filter-results';

type Props = ReturnType<typeof filterResults>['props'] & {
  apply: (next: Partial<Selection>) => void;
};

// 普通滚轮也能浏览被挤出中栏的分类，触控板横滑和浏览器缩放沿用原生行为。
function scrollCategories(event: WheelEvent) {
  const strip = event.currentTarget as HTMLElement;
  if (event.ctrlKey || event.shiftKey || event.deltaX || !event.deltaY || strip.scrollWidth <= strip.clientWidth)
    return;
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

export function Filters({ m, raw, families, branches, hint, fragmentCount, apply }: Props) {
  const bar = useRef<HTMLDivElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const keyboardOpen = useRef(false);
  const opener = useRef<HTMLButtonElement | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const [panel, show] = useState<string | null>(null);
  const [pinned, pin] = useState(false);
  const [query, search] = useState('');
  const reduce = useReducedMotion();
  const options = scopeOptions(m);
  const scope = options.available;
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
        {id === 'scope' && <Icon name="settings" size={14} />}
        {summary && <span data-tip={summary}>{summary}</span>}
        <Icon name="chevronDown" />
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
          const subject = items.some(({ section }) => section.subjects.some((s) => s.kind === m.subject))
            ? label(m.subject)
            : subjectName(m.subject);
          const caption = [label(group || 'ALL'), selected && label(m.tag), selected && subject]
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
                data-tip={caption}
                onPress={() => {
                  close();
                  apply({ group, tag: '', subject: '' });
                }}
              >
                {caption}
              </Button>
              {more &&
                expander(group, t('细分', 'Filter ') + (group ? label(group) : t('全部事件', 'all events')))}
            </div>
          );
        })}
        {raw.length > 1 &&
          expander('raw', t('原始分类', 'Original category'), m.raw || t('原始分类', 'Original category'))}
        {scope && expander('scope', t('显示范围', 'Display options'), options.title || t('范围', 'Scope'))}
        {m.noIndependent && <small>{t('无独立音频', 'No unique audio')}</small>}
      </div>
      {(hint || !!fragmentCount) && (
        <div className="facet-summary">
          {hint && <span title={hint}>{hint}</span>}
          {!!fragmentCount && (
            <Button aria-pressed={!!m.showFragments} onPress={() => apply({ showFragments: !m.showFragments })}>
              {m.showFragments ? t('隐藏', 'Hide') : t('展开', 'Show')} {fragmentCount}
              {t(' 个预加载片段', fragmentCount === 1 ? ' preloaded clip' : ' preloaded clips')}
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
                  {raw.length > 8 && needle(t('搜索原始分类', 'Search original categories'))}
                  <Options
                    title={t('原始分类', 'Original category')}
                    selected={m.raw}
                    values={[['', label('ALL')], ...raw.filter(contains).map((v): Option => [v, v])]}
                    choose={(raw) => {
                      apply({ raw });
                      close();
                    }}
                  />
                </>
              ) : panel === 'scope' ? (
                <ScopeOptions m={m} options={options} apply={apply} />
              ) : (
                <>
                  {(actions.length > 1 || action) && (
                    <Options
                      title={panel === 'ability' ? t('技能键位', 'Ability key') : t('动作', 'Action')}
                      selected={action}
                      values={[['', label('ALL')], ...actions]}
                      choose={(tag) => {
                        search('');
                        apply({ group: panel!, tag, subject: '' });
                        if (
                          !pinned &&
                          !branch.some(({ section }) => (!tag || section.tag === tag) && section.subjects.length)
                        )
                          close();
                      }}
                    />
                  )}
                  {(names.size > 0 || who) && (
                    <>
                      {subjectsCount > 14 && needle(t('搜索关联对象', 'Search related names'))}
                      <RelatedOptions
                        names={names}
                        selected={who}
                        matches={contains}
                        choose={(subject) => {
                          apply({ group: panel!, tag: action, subject });
                          close();
                        }}
                      />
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
