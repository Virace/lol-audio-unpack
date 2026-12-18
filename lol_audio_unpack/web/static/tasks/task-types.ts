import type { ExportFormat, SampleFormat } from '../delivery/formats';
import type { TrackScope } from '../shared/track-types';

export type TaskStatus = 'running' | 'cancelling' | 'ok' | 'partial' | 'cancelled' | 'failed' | 'skipped';
type TaskAction = 'archive' | 'export' | 'audit';
type TaskKind = 'batch' | 'selection';

type Overall = {
  total: number;
  completed: number;
  unit: string;
  object_name?: string;
  mode?: string;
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
};

export type ReportRow = Totals & {
  target: string;
  status: TaskStatus;
  object_id?: string;
  object_name?: string;
  positions?: number;
  mode?: string;
  error?: string;
  reason?: string;
  export?: string;
  export_errors?: { error?: string }[];
  details?: Record<string, number>;
};

export type TaskResult = {
  action: TaskAction;
  targets?: ReportRow[];
  history_error?: string;
  error?: string;
  output?: string;
  folder?: string;
  reveal_file?: string;
};

// task_id 指向本机主任务，record_id 指向持久记录。历史重跑后会得到新的主任务。
export type Task = {
  id: string;
  record_id?: number;
  request_id?: string;
  submission?: string;
  action: TaskAction;
  kind: TaskKind;
  status: TaskStatus;
  label: string;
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
  history_error?: string;
  error?: string;
  retryable?: { targets: number; files: number };
  result?: TaskResult;
};

export type TaskSummary = {
  id?: number | null;
  task_id: string;
  label: string;
  status: TaskStatus;
  at: string;
  sources?: string;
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
  preferred?: string;
  source: string;
};

export type TaskRecord = TaskSummary &
  CopyOptions & {
    action: TaskAction;
    kind: TaskKind;
    elapsed?: number | null;
    retry_of?: string;
    retry_failed?: boolean;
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
  openFolder: (path: string) => void;
  repeat: (record: TaskRecord) => Promise<unknown>;
  retry: (record: TaskRecord) => Promise<unknown>;
  retryFailed: (record: TaskRecord) => Promise<unknown>;
};
