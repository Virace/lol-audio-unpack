// 批量参数中的版本文字与本地文件身份分开保存，重试沿用原选择。
export type Entry = {
  id: string;
  group: 'map' | 'champion';
  name: string;
  number?: number;
  title?: string;
  special?: string;
  prime_alias?: string;
};
export type Source = {
  scope: { client: string; locale: string };
  builds: Record<string, string>;
  source_stamp: string;
  label: string;
  entries: Entry[];
};
