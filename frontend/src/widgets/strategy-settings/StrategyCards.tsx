import { useMutation } from "@tanstack/react-query";
import { Pencil, ScanSearch, Crosshair, TrendingUp, Zap } from "lucide-react";

import {
  strategyApi,
  type StrategyConfig,
  type ScanResult,
  getStrategyGuide,
  getStrategySchedule,
} from "@/entities/strategy";
import { Badge } from "@/shared/ui/Badge";
import { getStrategyAccentLine, getStrategyBorderColor, getStrategyColorValue } from "@/shared/lib/strategy-label";

function StrategyTypeIcon({ type, color, active }: { type: string; color: string; active: boolean }) {
  const style = { color: active ? color : `${color}CC` };
  if (type.includes("scalp")) return <Zap size={15} style={style} />;
  if (type.includes("swing")) return <TrendingUp size={15} style={style} />;
  return <Crosshair size={15} style={style} />;
}

function CompactMetric({
  label,
  value,
  emphasize = false,
}: {
  label: string;
  value: string;
  emphasize?: boolean;
}) {
  return (
    <div className="rounded-xl border border-line/60 bg-bg px-3 py-2.5">
      <p className="text-[10px] uppercase tracking-wider text-text-3">{label}</p>
      <p className={`mt-1 text-sm ${emphasize ? "font-semibold text-text" : "font-medium text-text-2"} ${value.length > 18 ? "leading-5" : ""}`}>{value}</p>
    </div>
  );
}

function formatSizingValue(value: unknown): string {
  if (value == null || Number.isNaN(Number(value))) return "-";
  return `${(Number(value) * 100).toFixed(0)}%`;
}

export function StrategySummaryBar({
  activeStrategies,
  totalStrategies,
  totalAllocation,
}: {
  activeStrategies: number;
  totalStrategies: number;
  totalAllocation: number;
}) {
  const allocationPct = totalAllocation * 100;
  const allocationTone = allocationPct > 100 ? "text-up-400" : "text-positive-400";

  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      <div className="ui-card p-4">
        <p className="text-[11px] uppercase tracking-wider text-text-3">활성 전략</p>
        <p className="mt-1 text-2xl font-bold num">
          {activeStrategies}
          <span className="ml-1 text-sm text-text-3">/ {totalStrategies}</span>
        </p>
      </div>
      <div className="ui-card p-4">
        <p className="text-[11px] uppercase tracking-wider text-text-3">총 자금 배분</p>
        <p className={`mt-1 text-2xl font-bold num ${allocationTone}`}>{allocationPct.toFixed(0)}%</p>
      </div>
      <div className="ui-card p-4">
        <p className="text-[11px] uppercase tracking-wider text-text-3">운영 상태</p>
        <p className="mt-1 text-sm text-text-2">
          {allocationPct > 100 ? "배분 비율이 100%를 초과합니다." : "배분 비율과 전략 상태가 정상 범위입니다."}
        </p>
      </div>
    </div>
  );
}

export function StrategyGroupSection({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-3">
      <div className="px-1">
        <h2 className="text-sm font-semibold text-text">{title}</h2>
        <p className="mt-0.5 text-xs text-text-3">{description}</p>
      </div>
      <div className="grid grid-cols-1 gap-3 2xl:grid-cols-2">{children}</div>
    </div>
  );
}

export function StrategyCard({
  config,
  onToggle,
  onEdit,
  onScanDone,
  isToggling,
}: {
  config: StrategyConfig;
  onToggle: () => void;
  onEdit: () => void;
  onScanDone: (r: ScanResult) => void;
  isToggling: boolean;
}) {
  const cfg = config.config as Record<string, any>;
  const strategyType = cfg.strategyType || cfg.strategy_type || "default";
  const guide = getStrategyGuide(config);
  const schedule = getStrategySchedule(config);
  const risk = cfg.risk || {};
  const hasScan = ["swing", "swing_rsi_momentum", "swing_ma20_pullback", "closing_price", "breakout", "pullback"].includes(strategyType);
  const scanMut = useMutation({
    mutationFn: () => strategyApi.runScan(config.id),
    onSuccess: (data) => onScanDone(data),
    onError: (error: any) => {
      alert(error?.response?.data?.error?.message || "스캔 실패");
    },
  });

  const strategyColorValue = getStrategyColorValue(strategyType);
  const borderColor = getStrategyBorderColor(strategyType);
  const accentLine = getStrategyAccentLine(strategyType);
  const cardBorderStyle = { borderColor: config.isActive ? `${strategyColorValue}66` : `${strategyColorValue}2E` };
  const titleStyle = { color: strategyColorValue };
  const iconBgStyle = { backgroundColor: config.isActive ? `${strategyColorValue}20` : `${strategyColorValue}10` };
  const activeBadgeStyle = { backgroundColor: `${strategyColorValue}1F`, color: strategyColorValue };
  const inactiveBadgeStyle = { backgroundColor: `${strategyColorValue}12`, color: `${strategyColorValue}CC` };
  const modeBadgeStyle = {
    backgroundColor: `${strategyColorValue}18`,
    color: config.isActive ? strategyColorValue : `${strategyColorValue}CC`,
    border: `1px solid ${config.isActive ? `${strategyColorValue}55` : `${strategyColorValue}33`}`,
  };
  const capitalAllocationPct = ((cfg.capital_allocation_pct ?? cfg.capitalAllocationPct ?? 0) as number) * 100;
  const maxHoldings = risk.max_concurrent_holdings ?? cfg.max_holdings ?? cfg.maxHoldings ?? "-";
  const strategySummary = `${guide.buyTiming} / ${guide.sellTiming}`;
  const sizing = cfg.position_sizing ?? {};
  const positionSizingText = sizing.min_ratio === sizing.max_ratio
    ? formatSizingValue(sizing.max_ratio)
    : [
        formatSizingValue(sizing.min_ratio),
        formatSizingValue(sizing.base_ratio),
        formatSizingValue(sizing.max_ratio),
      ].join(" / ");

  return (
    <div className={`ui-card overflow-hidden ${borderColor}`} style={cardBorderStyle}>
      {config.isActive && <div className={`h-px bg-gradient-to-r from-transparent ${accentLine} to-transparent opacity-60`} />}
      <div className="p-4 sm:p-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
          <div className="flex min-w-0 flex-1 items-start gap-3">
            <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl" style={iconBgStyle}>
              <StrategyTypeIcon type={strategyType} color={strategyColorValue} active={config.isActive} />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-sm font-semibold" style={titleStyle}>{config.displayName}</h3>
                {config.isActive
                  ? <Badge variant="default" className="border border-transparent" style={activeBadgeStyle}>사용 중</Badge>
                  : <Badge variant="default" className="border border-transparent" style={inactiveBadgeStyle}>미사용</Badge>}
                <span className="rounded-full px-2 py-0.5 text-[10px]" style={modeBadgeStyle}>
                  {schedule.mode === "realtime" ? "실시간" : "예약형"}
                </span>
              </div>
              <p className="mt-1 line-clamp-2 text-xs text-text-3">{guide.summary}</p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 lg:justify-end">
            {hasScan && (
              <button
                onClick={() => { if (!scanMut.isPending && window.confirm("종목 스캔을 실행하시겠습니까?\n(1~2분 소요될 수 있습니다)")) scanMut.mutate(); }}
                disabled={scanMut.isPending}
                className="flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs text-text-3 transition-colors hover:bg-brand/10 hover:text-brand disabled:opacity-50"
              >
                <ScanSearch size={12} className={scanMut.isPending ? "animate-spin" : ""} />
                {scanMut.isPending ? "스캔 중..." : "스캔"}
              </button>
            )}
            <button onClick={onEdit} className="flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs text-text-3 transition-colors hover:bg-surface-2 hover:text-text"><Pencil size={12} />편집</button>
            <label className={`flex items-center gap-1.5 cursor-pointer select-none ${isToggling ? "opacity-50 pointer-events-none" : ""}`}>
              <div
                onClick={onToggle}
                className={`relative h-5 w-9 rounded-full transition-colors ${config.isActive ? "" : "bg-line"}`}
                style={config.isActive ? { backgroundColor: strategyColorValue } : undefined}
              >
                <span className={`absolute left-0.5 top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${config.isActive ? "translate-x-4" : "translate-x-0"}`} />
              </div>
            </label>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-2 xl:grid-cols-5">
          <CompactMetric label="스크리닝 시점" value={schedule.scanTime} />
          <CompactMetric label="진입 윈도우" value={schedule.entryWindow} />
          <CompactMetric label="청산 기준" value={schedule.exitTime} />
          <CompactMetric label="예산 비중" value={`${capitalAllocationPct.toFixed(0)}%`} emphasize />
          <CompactMetric label={sizing.min_ratio === sizing.max_ratio ? "종목당 투입 (잔여 대비)" : "포지션 Min/Base/Max"} value={positionSizingText} />
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2 xl:grid-cols-[1.4fr,1fr]">
          <div className="rounded-xl border border-line/60 bg-bg px-3 py-3">
            <p className="text-[10px] uppercase tracking-wider text-text-3">매수/매도 기본 전략</p>
            <p className="mt-1 text-sm leading-5 text-text-2">{strategySummary}</p>
          </div>
          <div className="rounded-xl border border-line/60 bg-bg px-3 py-3">
            <p className="text-[10px] uppercase tracking-wider text-text-3">운영 한도</p>
            <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-sm text-text-2">
              <span>동시 보유 한도 {maxHoldings}개</span>
              {risk.daily_max_trades != null && <span>일일 거래 한도 {risk.daily_max_trades}건</span>}
              {risk.max_consecutive_losses != null && <span>연속 손실 한도 {risk.max_consecutive_losses}회</span>}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
