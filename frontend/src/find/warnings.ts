import { t } from '../shared/i18n';
import { errorText, errorWithId, type ErrorRecord } from '../shared/http';

export type Warnings = { warnings?: string[]; warning_details?: ErrorRecord[] };
export type Warning = () => string;

// 只保留警告本身，避免切换语言时再查询来源或让警告持有整个媒体目录。
export function warningsFor({ warnings = [], warning_details }: Warnings): Warning[] {
  return warnings.map((text, index) => {
    const detail = warning_details?.[index];
    return detail ? () => errorWithId(detail) : () => text;
  });
}

export class SearchError extends Error {
  constructor(
    readonly zh: string,
    readonly en: string,
  ) {
    super();
  }
  override get message() {
    return t(this.zh, this.en);
  }
}

export function warningFor(error: unknown): Warning {
  return () => errorText(error);
}
