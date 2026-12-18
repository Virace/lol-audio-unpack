import { formats, samples, type ExportFormat, type SampleFormat } from './formats';
import { settings } from '../settings/preferences';

export type DeliveryPreferences = {
  format: ExportFormat;
  sample_format: SampleFormat;
  group_type: boolean;
  group_event: boolean;
  hardlink: boolean;
};

export function deliveryPreferences(format = settings.format): DeliveryPreferences {
  const { sample_format, group_type, group_event, hardlink } = settings;
  return { format, sample_format, group_type, group_event, hardlink };
}

type SelectProps<K extends string> = {
  id: string;
  label: string;
  labels: Record<K, string>;
  value: K;
  onChange: (value: K) => void;
};

function SelectBox<K extends string>({ id, label, labels, value, onChange }: SelectProps<K>) {
  return (
    <div className="line space">
      <label htmlFor={id}>{label}</label>
      <select className="input" id={id} value={value} onChange={(event) => onChange(event.target.value as K)}>
        {Object.keys(labels).map((key) => (
          <option key={key} value={key}>
            {labels[key as K]}
          </option>
        ))}
      </select>
    </div>
  );
}

type Props = {
  values: DeliveryPreferences;
  onChange: (values: DeliveryPreferences) => void;
  exporting?: boolean;
  organized?: boolean;
  alongside?: boolean;
};

// 平铺或批量期间另存只限制本次可用的选项，保留用户在设置中选择的默认分组和硬链接偏好。
export function DeliveryFields({
  values,
  onChange,
  exporting = false,
  organized = true,
  alongside = false,
}: Props) {
  return (
    <div className="export-options">
      <SelectBox
        id="format"
        label={exporting ? '保存格式' : '默认导出格式'}
        labels={formats}
        value={values.format}
        onChange={(format) => onChange({ ...values, format })}
      />
      <div id="samples" hidden={values.format === 'wem'}>
        <SelectBox
          id="sampling"
          label="WAV 采样格式"
          labels={samples}
          value={values.sample_format}
          onChange={(sample_format) => onChange({ ...values, sample_format })}
        />
      </div>
      <div className="line wrap" hidden={!organized}>
        <span>输出分组</span>
        <label>
          <input
            type="checkbox"
            id="group_type"
            checked={values.group_type}
            disabled={!organized}
            onChange={(event) => onChange({ ...values, group_type: event.target.checked })}
          />
          按音频类型
        </label>
        <label hidden={alongside}>
          <input
            type="checkbox"
            id="group_event"
            checked={values.group_event}
            disabled={!organized || alongside}
            onChange={(event) => onChange({ ...values, group_event: event.target.checked })}
          />
          按事件
        </label>
      </div>
      <div id="link-option" hidden={values.format === 'wav' || alongside}>
        <label>
          <input
            type="checkbox"
            id="hardlink"
            checked={values.hardlink}
            onChange={(event) => onChange({ ...values, hardlink: event.target.checked })}
          />
          原件使用硬链接
        </label>
        <small>仅限同一卷。原地修改会同时改动库内原件，WAV 始终独立保存。</small>
      </div>
    </div>
  );
}
