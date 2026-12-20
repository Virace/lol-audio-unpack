import { formatNumber, t } from '../shared/i18n';
import { label } from '../shared/labels';
import type { SkinSelection } from '../skins/skin-model';
import type { BatchState, Entry } from './batch-model';
import type { BatchRange } from './batch-range';

export function filterLabels() {
  return {
    all: label('ALL'),
    VO: label('VO'),
    SFX: t('音效', 'SFX'),
    MUS: label('MUS'),
    onlyLobby: t('仅选人', 'Lobby'),
  };
}

export function lobbyLabel(filter: BatchState['filter']) {
  if (filter === 'VO') return t('选用语音和禁用语音', 'pick and ban voice lines');
  if (filter === 'SFX') return t('选人音效', 'champion select SFX');
  return t('选用语音、禁用语音和选人音效', 'pick and ban voice lines and champion select SFX');
}

export type ScanResult = { found: number; hidden: number } | { maps: number };

export function scanSummary({ pending, requests, found, failures }: BatchRange, result: ScanResult | null) {
  if (pending) {
    const progress = formatNumber(requests.length - pending) + '/' + formatNumber(requests.length);
    const count = formatNumber(found);
    return t(
      `正在查找英雄音乐 · ${progress} · 已找到 ${count} 位`,
      `Checking champion music · ${progress} · ${count} found`,
    );
  }
  if (failures.length) {
    const count = formatNumber(failures.length);
    return t(count + ' 个来源读取失败，未计入本次范围', 'Unreadable sources excluded · ' + count);
  }
  if (!result) return '';
  if ('maps' in result) {
    const count = formatNumber(result.maps);
    return t(`仅选人已隐藏 ${count} 个地图及公共资源`, `Lobby hides maps and common assets (${count})`);
  }
  const matches = formatNumber(result.found);
  const hidden = formatNumber(result.hidden);
  return t(
    `找到 ${matches} 位有音乐的英雄 · 已隐藏 ${hidden} 位`,
    `Champions with music · ${matches} found, ${hidden} hidden`,
  );
}

export function scopeHint(unique: boolean, lobby: boolean, includesMap: boolean) {
  if (!unique)
    return lobby
      ? t('包含所选模式的共用选人音频。', 'Includes shared lobby audio for the selected modes.')
      : t('包含所选皮肤共用的声音，无需另选原皮。', 'Includes shared audio even if you skip the base skin.');
  if (lobby)
    return t(
      '若选普通模式，保留全部选人音频。经典模式只取与普通版不同的选人音频。',
      'Standard keeps all lobby audio. Classic keeps only audio that differs from Standard.',
    );
  return (
    t(
      '普通皮肤跳过与原皮或主款共用的声音，已选原皮保留。经典模式只取普通版所有皮肤都没有的声音。',
      'Standard skips sounds shared with the base or parent skin. Selected base skins are kept. Classic keeps only sounds absent from all Standard skins.',
    ) + (includesMap ? t('地图不受影响。', ' Maps are unaffected.') : '')
  );
}

export function scopeLabel([entry, classic]: Entry[], selected: SkinSelection) {
  const ordinary = selected.get(entry.id);
  const special = classic && selected.get(classic.id);
  if (classic && ordinary !== undefined && special !== undefined) {
    if (ordinary === null && special === null) return t('普通＋经典', 'Both modes');
    if (ordinary?.length === 1 && special?.length === 1 && ordinary[0] === special[0])
      return t('双模式 #', 'Both #') + ordinary[0];
    return t('双模式自选', 'Both · custom');
  }
  const mode = classic ? label(special !== undefined ? 'classic' : 'ordinary') : '';
  const skins = special !== undefined ? special : ordinary;
  if (!skins) return mode ? t('仅' + mode + '模式', mode) : t('全部皮肤', 'All skins');
  if (skins.length === 1) {
    if (!skins[0]) return mode ? t(mode + '原皮肤', mode + ' #0') : label('base_skin');
    return (mode || label('skin')) + ' #' + skins[0];
  }
  const count = formatNumber(skins.length);
  return t((mode || '已选') + ' ' + count + ' 款', mode ? mode + ' · ' + count : count + ' skins');
}
