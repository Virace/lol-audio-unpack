import { Button } from 'react-aria-components';
import { t, language } from '../shared/i18n';
import { label, subjectName } from '../shared/labels';
import type { Model, Option, Selection } from './filter-results';

export function Options({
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

export function scopeOptions(m: Model) {
  const division = m.numbers.length > 1;
  const shared = m.inherited || m.ordinary || m.hasBase;
  const empty = m.view === 'events' && m.type === 'ALL' && m.events.some((e) => !e.tracks.length);
  const sources: Option[] = [
    ['', t('全部归属', 'All skins')],
    ['own', t('仅单款使用', 'One skin only')],
    ['shared', t('多款共用', 'Shared by skins')],
  ];
  const title = [
    division && m.division && sources.find(([k]) => k === m.division)?.[1],
    shared &&
      m.hideShared &&
      (m.inherited || m.ordinary ? t('仅独立', 'Unique only') : t('隐藏共享', 'Shared hidden')),
    empty && m.showEmpty && t('含无媒体', 'Includes empty events'),
  ]
    .filter(Boolean)
    .join(' · ');
  return { available: division || shared || empty, title, sources, division, shared, empty };
}

export function ScopeOptions({
  m,
  options,
  apply,
}: {
  m: Model;
  options: ReturnType<typeof scopeOptions>;
  apply: (next: Partial<Selection>) => void;
}) {
  return (
    <>
      {options.division && (
        <Options
          title={t('皮肤归属', 'Skin use')}
          selected={m.division}
          values={options.sources}
          choose={(division) => apply({ division })}
        />
      )}
      {options.shared && (
        <Options
          title={t('共享音频', 'Shared audio')}
          selected={String(m.hideShared)}
          values={[
            ['false', t('显示共享', 'Show shared')],
            [
              'true',
              m.inherited || m.ordinary
                ? t('仅看独立音频', 'Unique audio only')
                : t('隐藏原皮共享', 'Hide audio shared with base skin'),
            ],
          ]}
          choose={(key) => apply({ hideShared: key === 'true' })}
        />
      )}
      {options.empty && (
        <Options
          title={t('无媒体事件', 'Empty events')}
          selected={String(m.showEmpty)}
          values={[
            ['false', t('隐藏', 'Hide')],
            ['true', t('包含无媒体事件', 'Include events without media')],
          ]}
          choose={(key) => apply({ showEmpty: key === 'true' })}
        />
      )}
    </>
  );
}

export function RelatedOptions({
  names,
  selected,
  matches,
  choose,
}: {
  names: Map<string, Set<string>>;
  selected: string;
  matches: (text: string) => boolean;
  choose: (value: string) => void;
}) {
  return (
    <>
      <Options
        title={t('关联对象', 'Related to')}
        selected={selected}
        values={[['', label('ALL')], ...[...names.keys()].map((k): Option => [k, t('所有' + label(k), label(k))])]}
        choose={choose}
      />
      {[...names].map(([kind, items]) => (
        <Options
          key={kind}
          title={label(kind)}
          selected={selected}
          values={[...items]
            .filter((v) => matches(subjectName(v, 'zh')) || matches(subjectName(v, 'en')))
            .map((v): Option => [v, subjectName(v)])
            .sort((a, b) => a[1].localeCompare(b[1], language()))}
          choose={choose}
        />
      ))}
    </>
  );
}
