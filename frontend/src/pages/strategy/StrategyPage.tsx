import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Info, Lock, RotateCcw } from "lucide-react";

import {
  STRATEGY_GROUPS,
  getStrategyGuide,
  strategyApi,
  type ScanResult,
  type StrategyConfig,
} from "@/entities/strategy";
import { initStrategyLabels } from "@/shared/lib/strategy-label";
import { Button } from "@/shared/ui/Button";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Modal } from "@/shared/ui/Modal";
import { SlideOver } from "@/shared/ui/SlideOver";
import { Spinner } from "@/shared/ui/Spinner";
import {
  StrategyEditPanel,
  StrategyCard,
  StrategyGroupSection,
  StrategySummaryBar,
} from "@/widgets/strategy-settings";

const TABS = [
  { key: "strategy", label: "매매 전략" },
  { key: "env", label: "거래 환경" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

export function Component() {
  const [tab, setTab] = useState<TabKey>("strategy");
  const [editTarget, setEditTarget] = useState<StrategyConfig | null>(null);
  const [scanResult, setScanResult] = useState<ScanResult | null>(null);
  const qc = useQueryClient();

  const { data: configs, isLoading } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });
  const { data: engineParams } = useQuery({
    queryKey: ["engine-params"],
    queryFn: () => strategyApi.getEngineParams().then((r) => r.data),
  });

  useEffect(() => {
    if (configs) initStrategyLabels(configs as any);
  }, [configs]);

  const toggleMut = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      strategyApi.update(id, { isActive }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-configs"] }),
    onError: (error: any) => {
      alert(error?.response?.data?.error?.message || "전략 활성화 실패");
    },
  });

  const resetMut = useMutation({
    mutationFn: () => strategyApi.resetDefaults(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["strategy-configs"] });
      qc.invalidateQueries({ queryKey: ["engine-params"] });
    },
  });

  const strategyOrder: Record<string, number> = {
    swing: 0,
    swing_rsi_momentum: 1,
    swing_ma20_pullback: 2,
    closing_price: 3,
    breakout: 4,
    pullback: 5,
    daytrading: 6,
    scalping: 7,
    scalping_morning: 8,
    default: 99,
  };

  const getAllocPct = (cfg: Record<string, any>) =>
    (cfg.capital_allocation_pct ?? cfg.capitalAllocationPct ?? 0) as number;

  const strategies = (configs?.filter((c) => c.category === "strategy") ?? []).sort((a, b) => {
    const typeA = String((a.config as any).strategy_type ?? (a.config as any).strategyType ?? "");
    const typeB = String((b.config as any).strategy_type ?? (b.config as any).strategyType ?? "");
    return (strategyOrder[typeA] ?? strategyOrder.default) - (strategyOrder[typeB] ?? strategyOrder.default);
  });

  const activeStrategies = strategies.filter((strategy) => strategy.isActive).length;
  const totalAllocation = strategies
    .filter((strategy) => strategy.isActive)
    .reduce((sum, strategy) => sum + getAllocPct(strategy.config as Record<string, any>), 0);

  const groupedStrategies = STRATEGY_GROUPS.map((group) => ({
    ...group,
    items: strategies.filter((strategy) => {
      const type = String((strategy.config as any).strategy_type ?? (strategy.config as any).strategyType ?? "");
      return group.strategyTypes.includes(type);
    }),
  })).filter((group) => group.items.length > 0);

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg font-bold md:text-xl">전략 설정</h1>
        <p className="mt-0.5 text-xs text-text-3 md:text-sm">
          신호 그룹별 전략 현황을 확인하고 상세 설정은 우측 패널에서 편집
        </p>
      </div>

      <div className="animate-in flex gap-1 rounded-lg bg-bg p-1 delay-1">
        {TABS.map((entry) => (
          <button
            key={entry.key}
            onClick={() => setTab(entry.key)}
            className={`flex-1 rounded-md py-2 text-xs font-medium transition-colors ${
              tab === entry.key ? "bg-surface text-text shadow-sm" : "text-text-3 hover:text-text-2"
            }`}
          >
            {entry.label}
          </button>
        ))}
      </div>

      {isLoading ? (
        <Spinner size="lg" />
      ) : (
        <>
          {tab === "strategy" && (
            <section className="animate-in space-y-3">
              {strategies.length > 0 && (
                <StrategySummaryBar
                  activeStrategies={activeStrategies}
                  totalStrategies={strategies.length}
                  totalAllocation={totalAllocation}
                />
              )}

              {strategies.length === 0 ? (
                <div className="ui-card">
                  <EmptyState icon="📈" message="전략이 없습니다" />
                </div>
              ) : (
                groupedStrategies.map((group) => (
                  <StrategyGroupSection
                    key={group.key}
                    title={group.title}
                    description={group.description}
                  >
                    {group.items.map((config) => (
                      <StrategyCard
                        key={config.id}
                        config={config}
                        onToggle={() =>
                          toggleMut.mutate({ id: config.id, isActive: !config.isActive })
                        }
                        onEdit={() => setEditTarget(config)}
                        onScanDone={setScanResult}
                        isToggling={toggleMut.isPending}
                      />
                    ))}
                  </StrategyGroupSection>
                ))
              )}
            </section>
          )}

          {tab === "env" && (
            <section className="animate-in space-y-4">
              <EnvSection engineParams={engineParams} />
              <div className="ui-card">
                <div className="border-b border-line px-4 py-3 md:px-5">
                  <span className="text-sm font-semibold text-text-2">초기화</span>
                </div>
                <div className="flex flex-col gap-3 px-4 py-4 md:flex-row md:items-center md:justify-between md:px-5">
                  <div>
                    <p className="text-sm text-text-2">전략 기본값 복원</p>
                    <p className="mt-1 text-xs text-text-3">
                      모든 전략 설정(리스크 포함)을 서버 기본값으로 되돌립니다.
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={resetMut.isPending}
                    onClick={() => {
                      if (window.confirm("모든 설정을 기본값으로 복원하시겠습니까?")) {
                        resetMut.mutate();
                      }
                    }}
                  >
                    <RotateCcw size={13} />
                    {resetMut.isPending ? "초기화 중..." : "기본값 복원"}
                  </Button>
                </div>
              </div>
            </section>
          )}
        </>
      )}

      {editTarget && (
        <SlideOver
          title={`${editTarget.displayName} 설정`}
          description={getStrategyGuide(editTarget).summary}
          onClose={() => setEditTarget(null)}
          width="xl"
        >
          <StrategyEditPanel config={editTarget} onClose={() => setEditTarget(null)} />
        </SlideOver>
      )}

      {scanResult && (
        <Modal title="종목 스캔 결과" onClose={() => setScanResult(null)} size="lg">
          <ScanResultView result={scanResult} />
        </Modal>
      )}
    </div>
  );
}

function EnvSection({ engineParams }: { engineParams: any }) {
  const marketHours = engineParams?.marketHours;
  const items = [
    {
      label: "매매 수수료 🔒",
      value: `${((engineParams?.commissionRate ?? 0.00015) * 100).toFixed(3)}%`,
      desc: "매수·매도 양방향 (시스템 고정값)",
    },
    {
      label: "매도 세금 🔒",
      value: `${((engineParams?.taxRate ?? 0.0018) * 100).toFixed(2)}%`,
      desc: "증권거래세 코스닥 0.15% + 농특세 0.03% (시스템 고정값)",
    },
    { label: "정규장 🔒", value: marketHours?.regular ?? "09:00~15:30", desc: "KRX 정규 매매 시간" },
    { label: "진입 시작 🔒", value: marketHours?.entryStart ?? "09:30", desc: "시초가 변동 회피 후 신규 진입 허용" },
    { label: "강제 청산 🔒", value: marketHours?.forceExit ?? "15:20~15:30", desc: "스캘핑/데이트레이딩 당일 포지션 청산" },
    ...(marketHours?.preMarket
      ? [{ label: "장전 시간외", value: marketHours.preMarket, desc: "전일 종가 기준 체결 (실전만)" }]
      : []),
    ...(marketHours?.afterHoursClose
      ? [{ label: "장후 시간외", value: marketHours.afterHoursClose, desc: "당일 종가 기준 체결 (실전만)" }]
      : []),
    ...(marketHours?.afterHoursSingle
      ? [{ label: "시간외 단일가", value: marketHours.afterHoursSingle, desc: "10분 단위 단일가 매매 (실전만)" }]
      : []),
  ];

  return (
    <div className="ui-card">
      <div className="flex items-center justify-between border-b border-line px-4 py-3 md:px-5">
        <span className="text-sm font-semibold text-text-2">거래 환경</span>
        <span className="flex items-center gap-1 text-[11px] text-text-3">
          <Lock size={11} />
          시장/법정 규정
        </span>
      </div>
      <div className="divide-y divide-border">
        {items.map((item) => (
          <div key={item.label} className="flex items-center gap-4 px-4 py-3 opacity-80 md:px-5">
            <div className="flex-1">
              <div className="flex items-center gap-2">
                <span className="text-sm text-text-2">{item.label}</span>
                <div className="group relative">
                  <Info size={12} className="cursor-help text-text-3" />
                  <div className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1.5 -translate-x-1/2 rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 whitespace-nowrap text-[11px] text-text-2 opacity-0 transition-opacity group-hover:opacity-100">
                    {item.desc}
                  </div>
                </div>
              </div>
            </div>
            <span className="num text-sm font-medium text-text-2">{item.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function ScanResultView({ result }: { result: ScanResult }) {
  const tagColors: Record<string, string> = {
    매수후보: "info",
    "신규 크로스": "info",
    earnings: "info",
    contract: "info",
    positive: "info",
    미달: "default",
    기등록: "default",
    AI차단: "default",
  };
  const actionable = result.candidates.filter((candidate) => candidate.isActionable);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-4">
        <div className="rounded-md bg-bg px-3 py-1.5">
          <p className="text-[10px] text-text-3">매수 후보</p>
          <p className="num text-lg font-bold">{result.count}건</p>
        </div>
        <div className="rounded-md bg-bg px-3 py-1.5">
          <p className="text-[10px] text-text-3">전체 스캔</p>
          <p className="num text-lg font-bold">{result.candidates.length}건</p>
        </div>
      </div>

      {result.candidates.length === 0 ? (
        <p className="py-8 text-center text-sm text-text-3">조건에 맞는 종목이 없습니다.</p>
      ) : (
        <div className="max-h-[400px] space-y-2 overflow-y-auto">
          {result.candidates.map((candidate) => (
            <div
              key={candidate.stockCode}
              className={`rounded-lg bg-bg px-4 py-3 ${candidate.isActionable ? "" : "opacity-50"}`}
            >
              <div className="mb-1 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold">{candidate.corpName}</span>
                  <span className="num text-xs text-text-3">{candidate.stockCode}</span>
                  {candidate.tags.map((tag) => (
                    <Badge key={tag} variant={(tagColors[tag] ?? "default") as any}>
                      {tag}
                    </Badge>
                  ))}
                </div>
                <span className="num text-sm font-bold">{candidate.score}점</span>
              </div>
              <p className="mb-0.5 text-xs text-text-2">{candidate.headline}</p>
              {candidate.detail && <p className="line-clamp-2 text-[11px] text-text-3">{candidate.detail}</p>}
            </div>
          ))}
        </div>
      )}

      {actionable.length > 0 && (
        <p className="text-xs text-text-3">
          {actionable.length}건이 공시 분석 목록에 저장되었습니다. 다음 거래일에 자동 매수됩니다.
        </p>
      )}
    </div>
  );
}
