interface PaginationControlsProps {
  current: number;
  total: number;
  totalCount: number;
  onPrev: () => void;
  onNext: () => void;
  className?: string;
}

export function PaginationControls({
  current,
  total,
  totalCount,
  onPrev,
  onNext,
  className = "",
}: PaginationControlsProps) {
  if (totalCount <= 0) return null;

  return (
    <div className={`px-3 md:px-5 py-3 flex items-center justify-between border-t border-line ${className}`.trim()}>
      <span className="text-xs text-text-3">
        총 <span className="num text-text-2">{totalCount}</span>건
      </span>
      {total > 1 && (
        <div className="flex items-center gap-2 md:gap-3 text-xs">
          <button
            onClick={onPrev}
            disabled={current <= 1}
            className="text-text-3 hover:text-text transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1"
          >
            이전
          </button>
          <span className="num text-text-2 px-1">
            {current} / {total}
          </span>
          <button
            onClick={onNext}
            disabled={current >= total}
            className="text-text-3 hover:text-text transition-colors disabled:opacity-30 disabled:cursor-not-allowed px-1"
          >
            다음
          </button>
        </div>
      )}
    </div>
  );
}

