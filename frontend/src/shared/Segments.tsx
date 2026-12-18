import { useRef, useLayoutEffect } from 'react';
import { placeChoice } from './interaction';

type Props<T extends string> = {
  options: readonly (readonly [T, string])[];
  value: string;
  onChange: (key: T) => void;
  attribute?: string;
  className?: string;
  batchKey?: string;
  getId?: (key: T) => string;
  isDisabled?: (key: T) => boolean;
  getControls?: (key: T) => string;
  getTip?: (key: T) => string | undefined;
};

// React 持有选中状态。仅在布局确定后测量按钮，底色交给 CSS 做过渡。
export function Segments<T extends string>({
  options,
  value,
  onChange,
  attribute = 'value',
  className = '',
  batchKey,
  getId,
  isDisabled,
  getControls,
  getTip,
}: Props<T>) {
  const first = useRef<HTMLButtonElement>(null);
  const anchor = options[0]?.[0];
  useLayoutEffect(() => {
    const group = first.current?.parentElement;
    if (!group) return;
    group.classList.add('choice-strip');
    placeChoice(group, false);
    const resize = new ResizeObserver(() => placeChoice(group, false));
    resize.observe(group);
    return () => resize.disconnect();
  }, [anchor]);
  useLayoutEffect(() => {
    const group = first.current?.parentElement;
    if (group) placeChoice(group, true);
  }, [value, options]);
  return (
    <>
      {options.map(([id, label], index) => (
        <button
          key={id}
          ref={index === 0 ? first : undefined}
          type="button"
          {...{ ['data-' + attribute]: id }}
          className={[className, id === value ? 'active' : ''].filter(Boolean).join(' ')}
          id={getId?.(id)}
          disabled={isDisabled?.(id)}
          aria-controls={getControls?.(id)}
          data-b={batchKey}
          data-tip={getTip?.(id)}
          aria-pressed={id === value}
          onClick={() => onChange(id)}
        >
          {label}
        </button>
      ))}
    </>
  );
}
