import { t } from '../shared/i18n';
import { skinName } from '../shared/track-labels';

export type Skin = { id?: number; skin: number; name: string; parent?: number | null };
// 每个来源单独保存皮肤序号。null 表示整个来源，缺少键表示没有选中。
export type SkinSelection = Map<string, number[] | null>;
export type Sharing = {
  shared: Partial<Record<number, number>>;
  independent: Partial<Record<number, string[]>>;
};
export type Side = { alias: string; skins: Skin[]; sharing?: Sharing | null; special?: string };
type Link = {
  skin: number;
  prime: number | null;
  same: boolean | null;
  events_same: boolean | null;
  independent: string[] | null;
  unique_positions: number | null;
  same_skin_positions: number | null;
  positions: number | null;
  prime_positions: number | null;
};
export type Family = { ordinary: Side; classic?: Side; links?: Link[] };
export type Variant = Skin & {
  id: number;
  alias: string;
  classic: boolean;
  special?: string;
  types?: string[] | null;
  shared?: number;
  positions?: number | null;
  unique?: number | null;
  sameSkin?: number | null;
};
type Group = { id: number; variants: Variant[]; link?: Link };
export type SkinRow = {
  id: number;
  items: Variant[];
  child: boolean;
  fold?: string;
  open?: boolean;
  split?: boolean;
  link?: Link;
  hint?: string;
  modeRow?: boolean;
};
type SkinNode = Pick<SkinRow, 'id' | 'items' | 'split' | 'link'> & { kids: SkinNode[]; folded: boolean };

export const nameOf = (skin: Skin) => skinName(skin.name, skin.skin);
export const modeName = (variant: Variant) =>
  variant.classic || variant.special ? t('经典模式', 'Classic') : t('普通模式', 'Standard');

// 显示和勾选使用完整 ID。只合并已核对关联且序号相同的款式，其他经典炫彩留在各自的主款下。
function skinGroups({ ordinary, classic, links = [] }: Family) {
  const linked = new Map(links.map((link) => [link.skin, link]));
  const groups: Group[] = [];
  const prime = new Map<number, Group>();
  for (const side of [ordinary, classic]) {
    if (!side) continue;
    for (const skin of side.skins) {
      const isClassic = side === classic;
      const link = isClassic ? linked.get(skin.skin) : undefined;
      const shared = side.sharing?.shared[skin.skin];
      const variant: Variant = {
        ...skin,
        id: skin.id ?? skin.skin,
        alias: side.alias,
        classic: isClassic,
        special: side.special,
        types: link && shared == null ? link.independent : side.sharing?.independent[skin.skin],
        shared,
        positions: link?.positions,
        unique: link?.unique_positions,
        sameSkin: link?.same_skin_positions,
      };
      const paired = prime.get(skin.skin);
      if (link?.prime === skin.skin && paired) {
        paired.variants[0].positions = link.prime_positions;
        paired.variants.push(variant);
        paired.link = link;
      } else {
        const group = { id: variant.id, variants: [variant] };
        groups.push(group);
        if (!isClassic) prime.set(skin.skin, group);
      }
    }
  }
  return groups;
}

export function prepareSkins(family: Family, selected: SkinSelection, music: boolean) {
  const groups = skinGroups(family);
  const variants = groups.flatMap((group) => group.variants);
  const initial = new Set<number>();
  const parentGroups = new Map<number, number>();
  for (const group of groups) {
    for (const variant of group.variants) {
      parentGroups.set(variant.id, group.id);
      const ids = selected.get(variant.alias);
      if (ids === null || ids?.includes(variant.skin)) initial.add(variant.id);
    }
  }
  const expanded = new Map<number, boolean>();
  if (initial.size < variants.length) {
    for (const variant of variants) {
      if (!initial.has(variant.id) || variant.shared == null || variant.parent == null) continue;
      const parent = parentGroups.get(variant.parent);
      if (parent != null) expanded.set(parent, true);
    }
  }
  const shared = variants.some((s) => s.shared != null);
  const independent = !music && variants.some((s) => s.types != null);
  return { family, groups, initial, expanded, independent, shared };
}

export function selectedSkins(family: Family, ids: Set<number>, allowAll: boolean) {
  const result: SkinSelection = new Map();
  for (const side of [family.ordinary, family.classic]) {
    if (!side) continue;
    const numbers = side.skins.filter((s) => ids.has(s.id ?? s.skin)).map((s) => s.skin);
    if (numbers.length) {
      result.set(side.alias, allowAll && numbers.length === side.skins.length ? null : numbers);
    }
  }
  return result;
}

function matchesSkin(skin: Skin, query: string) {
  if (!query) return true;
  if (/^#?\d+$/.test(query)) {
    const number = Number(query.replace('#', ''));
    return skin.skin === number || skin.id === number;
  }
  const aliases = skin.skin === 0 ? '原皮肤 base skin' : '皮肤 ' + skin.skin + ' skin ' + skin.skin;
  return (skin.name + ' ' + aliases).toLowerCase().includes(query);
}

function skinTree(groups: Group[], mode: string, query: string) {
  const nodes: SkinNode[] = [];
  const byId = new Map<number, SkinNode>();
  for (const { id, variants, link } of groups) {
    let items = variants.filter((s) => !mode || s.alias === mode);
    // 完整 ID 精确定位某一侧，序号或名称可以匹配整款。
    if (/^#?\d{4,}$/.test(query)) items = items.filter((s) => matchesSkin(s, query));
    if (!items.length) continue;
    // 仅声明不同仍在同一行选择，事件随原始目标分别保留。
    const split = items.length > 1 && link?.same !== true;
    const node = { id, items, split, link, kids: [], folded: !split && items.every((s) => s.shared != null) };
    nodes.push(node);
    for (const s of items) byId.set(s.id, node);
  }
  const roots: SkinNode[] = [];
  const parents = new Set(nodes.map((node) => node.items[0].parent));
  const parentOf = (item: Variant) => (item.parent == null ? undefined : byId.get(item.parent));
  for (const node of nodes) {
    const skin = node.items[0];
    const parent = parentOf(skin);
    // 主款与原皮共用声音时，仍要保留主款自己的炫彩。
    const foldIntoBase = node.folded && skin.shared === 0 && !parents.has(skin.id);
    if (parent && (parent.items[0].skin !== 0 || foldIntoBase)) parent.kids.push(node);
    else roots.push(node);
  }
  return { roots, parentOf };
}

export function skinRows(
  groups: Group[],
  mode: string,
  query: string,
  only: boolean,
  collapse: boolean,
  expanded: Map<number, boolean>,
) {
  const { roots, parentOf } = skinTree(groups, mode, query);
  const rows: SkinRow[] = [];
  const matches = (node: SkinNode) => node.items.some((s) => matchesSkin(s, query));
  function append(node: SkinNode, child: boolean) {
    const { id, items, kids, split, link } = node;
    const direct = matches(node);
    const via = !direct && only ? kids.filter(matches) : [];
    // 原皮是独立音频的比较基准，本身没有新增类型也应可选。
    const show = (direct || via.length > 0) && (!only || items.some((s) => s.skin === 0 || s.types?.length));
    const open = expanded.get(id) ?? (!collapse || !!query);
    if (show) {
      const count = !only && !query ? kids.filter((k) => k.folded).length : 0;
      const fold = split
        ? count
          ? t('详情', 'details')
          : t('模式', 'modes')
        : count
          ? count +
            (items[0].skin
              ? t(' 款炫彩', count === 1 ? ' chroma' : ' chromas')
              : t(' 款', count === 1 ? ' skin' : ' skins'))
          : '';
      const parent = parentOf(items[0])?.items[0];
      const hint = via.length
        ? t('匹配 ', 'Matches ') + via.map((k) => nameOf(k.items[0])).join(t('、', ', '))
        : !child && parent?.skin
          ? t('主款 ', 'Parent skin ') + nameOf(parent)
          : '';
      rows.push({ id, items, child, fold, open, split, link, hint });
      if (split && open) {
        for (const s of items) rows.push({ id: s.id, items: [s], child: true, modeRow: true });
      }
    }
    for (const k of kids) {
      if (!show || open || !k.folded || query || only) append(k, show);
    }
  }
  for (const node of roots) append(node, false);
  return rows;
}
