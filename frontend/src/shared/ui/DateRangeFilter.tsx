/**
 * 기간 선택 공통 컴포넌트
 *
 * 프리셋 버튼(오늘/1주/1달/3달) + 커스텀 date input
 * 다크 테마 대응, 모바일 반응형
 */

import { useCallback, useMemo } from "react";
import dayjs from "dayjs";
import { ChevronLeft, ChevronRight } from "lucide-react";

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
  const today = useMemo(() => dayjs().format("YYYY-MM-DD"), []);

  const handlePreset = useCallback((days: number) => {
    onChange(getPresetRange(days));
  }, [onChange]);

  /**
   * 화살표로 기간 이동.
   * - 단위 = `to - from` (일수). 0(=오늘 프리셋)이면 1일 단위.
   * - direction: -1 이전 / +1 다음. 누적 클릭 시 매번 현재 span 기준으로 이동.
   * - 종료일은 오늘을 넘어갈 수 없다. 넘어가면 to=오늘로 클램프하고 from은 span 유지.
   */
  const handleShift = useCallback((direction: -1 | 1) => {
    const span = Math.max(0, dayjs(value.to).diff(value.from, "day"));
    const unit = span === 0 ? 1 : span;
    const delta = direction * unit;
    let nextFrom = dayjs(value.from).add(delta, "day").format("YYYY-MM-DD");
    let nextTo = dayjs(value.to).add(delta, "day").format("YYYY-MM-DD");
    if (nextTo > today) {
      nextTo = today;
      nextFrom = dayjs(today).subtract(span, "day").format("YYYY-MM-DD");
    }
    onChange({ from: nextFrom, to: nextTo });
  }, [value, onChange, today]);

  const canShiftForward = value.to < today;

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

      {/* 이동 버튼 + 날짜 입력 */}
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => handleShift(-1)}
          aria-label="이전 기간"
          title="이전 기간"
          className="h-7 w-7 flex items-center justify-center bg-bg border border-line rounded-md text-text-3 hover:text-text-2 hover:border-brand transition-colors"
        >
          <ChevronLeft size={14} />
        </button>
        <input
          type="date"
          value={value.from}
          max={today}
          onChange={(e) => onChange({ ...value, from: e.target.value })}
          className="h-7 px-2 text-[11px] num bg-bg border border-line rounded-md text-text-2 focus:outline-none focus:border-brand transition-colors"
        />
        <span className="text-text-3 text-[11px]">~</span>
        <input
          type="date"
          value={value.to}
          max={today}
          onChange={(e) => onChange({ ...value, to: e.target.value })}
          className="h-7 px-2 text-[11px] num bg-bg border border-line rounded-md text-text-2 focus:outline-none focus:border-brand transition-colors"
        />
        <button
          type="button"
          onClick={() => handleShift(1)}
          disabled={!canShiftForward}
          aria-label="다음 기간"
          title={canShiftForward ? "다음 기간" : "오늘 이후로는 이동할 수 없습니다"}
          className="h-7 w-7 flex items-center justify-center bg-bg border border-line rounded-md text-text-3 hover:text-text-2 hover:border-brand transition-colors disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:border-line disabled:hover:text-text-3"
        >
          <ChevronRight size={14} />
        </button>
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
