/**
 * 기간 선택 공통 컴포넌트
 *
 * 프리셋 버튼(오늘/1주/1달/3달) + 커스텀 date input
 * 다크 테마 대응, 모바일 반응형
 */

import { useCallback, useMemo } from "react";
import dayjs from "dayjs";

export interface DateRange {
  from: string; // ISO date string (YYYY-MM-DD)
  to: string;
}

interface DateRangeFilterProps {
  value: DateRange;
  onChange: (range: DateRange) => void;
}

const PRESETS = [
  { key: "today", label: "오늘", days: 0 },
  { key: "1w", label: "1주일", days: 7 },
  { key: "1m", label: "1달", days: 30 },
  { key: "3m", label: "3달", days: 90 },
] as const;

function getPresetRange(days: number): DateRange {
  const to = dayjs().format("YYYY-MM-DD");
  const from = days === 0
    ? to
    : dayjs().subtract(days, "day").format("YYYY-MM-DD");
  return { from, to };
}

function matchPreset(range: DateRange): string | null {
  const today = dayjs().format("YYYY-MM-DD");
  if (range.to !== today) return null;
  for (const p of PRESETS) {
    const preset = getPresetRange(p.days);
    if (range.from === preset.from) return p.key;
  }
  return null;
}

export function DateRangeFilter({ value, onChange }: DateRangeFilterProps) {
  const activePreset = useMemo(() => matchPreset(value), [value]);

  const handlePreset = useCallback((days: number) => {
    onChange(getPresetRange(days));
  }, [onChange]);

  return (
    <div className="flex items-center gap-1.5 flex-wrap">
      {/* 프리셋 버튼 */}
      <div className="flex gap-1 bg-bg rounded-lg p-0.5">
        {PRESETS.map((p) => (
          <button
            key={p.key}
            onClick={() => handlePreset(p.days)}
            className={`px-2.5 py-1 text-[11px] font-medium rounded-md transition-colors ${
              activePreset === p.key
                ? "bg-surface text-text shadow-sm"
                : "text-text-3 hover:text-text-2"
            }`}
          >
            {p.label}
          </button>
        ))}
      </div>

      {/* 날짜 입력 */}
      <div className="flex items-center gap-1.5">
        <input
          type="date"
          value={value.from}
          onChange={(e) => onChange({ ...value, from: e.target.value })}
          className="h-7 px-2 text-[11px] num bg-bg border border-line rounded-md text-text-2 focus:outline-none focus:border-brand transition-colors"
        />
        <span className="text-text-3 text-[11px]">~</span>
        <input
          type="date"
          value={value.to}
          onChange={(e) => onChange({ ...value, to: e.target.value })}
          className="h-7 px-2 text-[11px] num bg-bg border border-line rounded-md text-text-2 focus:outline-none focus:border-brand transition-colors"
        />
      </div>
    </div>
  );
}

/** 기본값: 오늘 */
export function getDefaultDateRange(): DateRange {
  return getPresetRange(0);
}

/** DateRange → API 파라미터 변환 (KST 기준 00:00:00 ~ 23:59:59) */
export function dateRangeToParams(range: DateRange): { from?: string; to?: string } {
  return {
    from: `${range.from}T00:00:00+09:00`,
    to: `${range.to}T23:59:59+09:00`,
  };
}
