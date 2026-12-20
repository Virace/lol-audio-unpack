import type { ExportFormat, SampleFormat } from '../delivery/formats';
import type { ErrorRecord } from '../shared/http';
import type { Language } from '../shared/i18n';
import type { TrackScope } from '../shared/track-types';

export type TaskStatus = 'running' | 'cancelling' | 'ok' | 'partial' | 'cancelled' | 'failed' | 'skipped';
type TaskAction = 'archive' | 'export' | 'audit';
type TaskKind = 'batch' | 'selection';

export type Overall = {
  total: number;
  completed: number;
  unit: string;
  unit_id?: 'tracks' | 'objects';
  object_name?: string;
  mode?: string;
};

type HistoryError = { history_error?: string; history_error_code?: string };
type TaskTitle = {
  label: string;
  kind?: TaskKind;
  action?: TaskAction;
  format?: ExportFormat;
  count?: number;
  object_count?: number;
  retry_failed?: boolean;
  naming_language?: Language;
};

export type Totals = {
  batch?: {
    written: number;
    reused: number;
    unavailable: number;
    decoded?: number;
    merged?: number;
    renamed?: number;
  };
  statuses?: Partial<Record<TaskStatus, number>>;
  relations?: { events: number; issues: number; missing_media: number };
  issue_counts?: Record<string, number>;
  unstarted?: number;
  duplicate_positions?: number;
  shared_positions?: number;
  lobby_positions?: number;
  multiple_sources?: number;
  unavailable?: number;
  lobby_missing?: string[];
  lobby_missing_kinds?: string[];
};

export type ReportRow = Totals &
  ErrorRecord & {
    target: string;
    status: TaskStatus;
    object_id?: string;
    object_name?: string;
    positions?: number;
    mode?: string;
    reason?: string;
    reason_code?: string;
    export?: string;
    export_errors?: ErrorRecord[];
    details?: Record<string, number>;
  };

export type TaskResult = ErrorRecord &
  HistoryError & {
    action: TaskAction;
    targets?: ReportRow[];
    output?: string;
    folder?: string;
    reveal_file?: string;
  };

// task_id 指向本机主任务，record_id 指向持久记录。历史重跑后会得到新的主任务。
export type Task = TaskTitle &
  ErrorRecord &
  HistoryError & {
    id: string;
    record_id?: number;
    request_id?: string;
    submission?: string;
    action: TaskAction;
    kind: TaskKind;
    status: TaskStatus;
    at: string;
    overall?: Overall;
    progress?: {
      target?: string;
      phase?: string;
      total?: number;
      merged?: number;
      completed?: number;
      unavailable?: number;
    };
    elapsed?: number;
    side_busy?: boolean;
    disconnected?: boolean;
    retryable?: { targets: number; files: number };
    result?: TaskResult;
  };

export type TaskSummary = TaskTitle & {
  id?: number | null;
  task_id: string;
  status: TaskStatus;
  at: string;
  sources?: string;
  source_names?: string[];
  source_lobby?: string;
  source_media_id?: number;
  version?: string;
  locale?: string;
  edition_count?: number;
};

export type CopyOptions = { include_version?: boolean; group_event?: boolean; separate?: boolean };
type Target = {
  id: string;
  object?: string;
  name?: string;
  mode?: string;
  skins?: number[];
  failed_count?: number;
};
type Item = {
  id: number;
  scope: TrackScope;
  title?: string;
  lobby?: string;
  preferred?: string;
  source: string;
};

export type TaskRecord = TaskSummary &
  CopyOptions & {
    action: TaskAction;
    kind: TaskKind;
    elapsed?: number | null;
    retry_of?: string;
    repeatable: boolean;
    count: number;
    omitted?: number;
    save_as?: boolean;
    hardlink?: boolean;
    options: CopyOptions & {
      format?: ExportFormat;
      sample_format?: SampleFormat;
      version?: string;
      locale?: string;
      edition_count?: number;
      naming_language?: Language;
      filter?: 'all' | 'VO' | 'SFX' | 'MUS' | 'category';
      category?: string;
      lobby?: boolean;
      unique_only?: boolean;
      save_as?: boolean;
      organized?: boolean;
      group_type?: boolean;
      hardlink?: boolean;
      filename?: string;
    };
    targets: Target[];
    items: Item[];
    overall?: Partial<Overall>;
    totals?: Totals;
  };

export type TaskContext = {
  source?: { entries: { id: string; name: string }[] } | null;
  api: (route: string, data?: object, signal?: AbortSignal) => Promise<unknown>;
  toast: (message: string) => void;
  blocked: () => boolean;
  cancel: () => void;
  recordsChanged: () => void;
  showLibrary: () => void;
  openFolder: (path: string, file?: string) => void;
  repeat: (record: TaskRecord) => Promise<unknown>;
  retry: (record: TaskRecord) => Promise<unknown>;
  retryFailed: (record: TaskRecord) => Promise<unknown>;
};
