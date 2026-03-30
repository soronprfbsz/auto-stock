import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Toggle } from "@/shared/ui/Toggle";
import { settingApi } from "@/entities/setting/api";
import { strategyApi } from "@/entities/strategy/api";
import type { TradingRule } from "@/entities/setting/model";
import { Lock, Info, RotateCcw } from "lucide-react";
import { Button } from "@/shared/ui/Button";

const RULE_TYPE: Record<string, { label: string; color: string }> = {
  risk:      { label: "리스크",  color: "text-red bg-red/10" },
  position:  { label: "포지션",  color: "text-amber bg-amber/10" },
  indicator: { label: "지표",    color: "text-gold bg-gold/10" },
  general:   { label: "일반",    color: "text-tx-3 bg-elevated" },
};

function buildRuleDescription(rule: TradingRule, activeExitRules?: Record<string, any>): string {
  const cfg = rule.ruleConfig;
  switch (rule.name) {
    case "기본 손절 규칙": {
      const basePct = ((cfg.max_stop_loss_pct ?? cfg.maxStopLossPct) as number) * 100;
      const activePct = activeExitRules
        ? ((activeExitRules.max_stop_loss_pct ?? activeExitRules.maxStopLossPct ?? cfg.max_stop_loss_pct ?? cfg.maxStopLossPct) as number) * 100
        : null;
      const activeNote = activePct != null && Math.abs(activePct - basePct) > 0.01
        ? ` (활성 전략 적용값: ${activePct.toFixed(1)}%)`
        : "";
      return `ATR\u00D7${cfg.stop_loss_atr_multiplier ?? cfg.stopLossAtrMultiplier} 기반 동적 손절. 기본 ${basePct.toFixed(1)}% 제한.${activeNote}`;
    }
    case "일일 거래 제한": {
      const trades = cfg.daily_max_trades ?? cfg.dailyMaxTrades;
      const amount = ((cfg.daily_max_order_amount ?? cfg.dailyMaxOrderAmount) as number) / 10000;
      return `일일 최대 ${trades}건, 최대 주문금액 ${amount.toLocaleString()}만원 제한.`;
    }
    case "포지션 크기 제한": {
      const ratio = ((cfg.max_position_ratio ?? cfg.maxPositionRatio) as number) * 100;
      const losses = cfg.max_consecutive_losses ?? cfg.maxConsecutiveLosses;
      return `종목당 최대 총자산의 ${ratio.toFixed(0)}% 투자. 연속 손실 ${losses}회 시 당일 거래 중단.`;
    }
    case "RSI 과매수/과매도":
      return `RSI ${cfg.period}기간, 과매도 ${cfg.oversold} 이하 매수, 과매수 ${cfg.overbought} 이상 매도 신호.`;
    case "거래량 급증 감지":
      return `${cfg.ma_period ?? cfg.maPeriod}일 평균 대비 ${cfg.threshold}배 이상 거래량 급증 시 매수 신호 발생.`;
    default:
      return rule.description ?? "";
  }
}

export function Component() {
  const queryClient = useQueryClient();

  const { data: rulesData, isLoading } = useQuery({
    queryKey: ["trading-rules"],
    queryFn: () => settingApi.getTradingRules().then((r) => r.data),
  });

  const { data: engineParams } = useQuery({
    queryKey: ["engine-params"],
    queryFn: () => settingApi.getEngineParams().then((r) => r.data),
  });

  const { data: strategyConfigs } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });

  const riskConfig = strategyConfigs
    ?.find((c) => c.category === "risk")?.config as Record<string, any> | undefined;

  const activeStrategy = strategyConfigs?.find((c) => c.category === "strategy" && c.isActive);
  const activeExitRules = (activeStrategy?.config as Record<string, any>)?.exit_rules
    ?? (activeStrategy?.config as Record<string, any>)?.exitRules
    ?? undefined;

  const resetMutation = useMutation({
    mutationFn: () => settingApi.resetDefaults(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["trading-rules"] });
      queryClient.invalidateQueries({ queryKey: ["strategy-configs"] });
      queryClient.invalidateQueries({ queryKey: ["engine-params"] });
    },
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) =>
      settingApi.updateTradingRule(id, { isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["trading-rules"] }),
  });

  const activeCount = rulesData?.items.filter((r) => r.isActive).length ?? 0;
  const totalCount = rulesData?.items?.length ?? 0;

  const tradingEnvItems = [
    {
      label: "AI 호출 쿨다운",
      value: `${engineParams?.aiCallCooldownSec ?? 60}초`,
      desc: "동일 종목 AI 판단 최소 간격",
    },
    {
      label: "시초가 대기",
      value: `${engineParams?.marketOpenBufferMin ?? 30}분`,
      desc: "장 시작 후 신규 진입 대기",
    },
    {
      label: "AI 최소 신뢰도",
      value: `${(((engineParams as any)?.minConfidence ?? 0.5) * 100).toFixed(0)}%`,
      desc: "이하면 매매 신호 무시",
    },
    {
      label: "매매 수수료",
      value: `${((engineParams?.commissionRate ?? 0.00015) * 100).toFixed(3)}%`,
      desc: "매수·매도 양방향",
    },
    {
      label: "매도 세금",
      value: `${((engineParams?.taxRate ?? 0.0018) * 100).toFixed(2)}%`,
      desc: "증권거래세",
    },
  ];

  const riskEnvItems = riskConfig
    ? [
        {
          label: "최대 보유 종목",
          value: `${riskConfig.maxConcurrentHoldings ?? riskConfig.max_concurrent_holdings ?? "-"}개`,
          desc: "동시 보유 가능한 최대 종목 수",
        },
        {
          label: "일일 최대 거래",
          value: `${riskConfig.dailyMaxTrades ?? riskConfig.daily_max_trades ?? "-"}건`,
          desc: "하루 최대 거래 건수",
        },
        {
          label: "일일 주문 한도",
          value: `${(((riskConfig.dailyMaxOrderAmount ?? riskConfig.daily_max_order_amount ?? 0) as number) / 10000).toLocaleString()}만원`,
          desc: "하루 최대 주문 금액",
        },
        {
          label: "일일 손실률 한도",
          value: `${(((riskConfig.dailyMaxLossRate ?? riskConfig.daily_max_loss_rate ?? 0) as number) * 100).toFixed(1)}%`,
          desc: "일일 최대 허용 손실률",
        },
        {
          label: "동일 종목 간격",
          value: `${riskConfig.minOrderIntervalSec ?? riskConfig.min_order_interval_sec ?? "-"}초`,
          desc: "같은 종목 재주문 최소 대기",
        },
      ]
    : [];

  const allEnvItems = [...tradingEnvItems, ...riskEnvItems];

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">시스템 설정</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">매매 원칙 및 시스템 설정</p>
      </div>

      <div className="ui-card animate-in delay-1">
        <div className="px-4 md:px-5 py-3 border-b border-border flex items-center justify-between">
          <span className="text-sm font-semibold text-tx-2">매매 원칙</span>
          {totalCount > 0 && (
            <span className="text-xs text-tx-3">
              활성 <span className="num text-tx-2">{activeCount}</span>
              <span className="mx-1 opacity-30">/</span>
              전체 <span className="num text-tx-2">{totalCount}</span>
            </span>
          )}
        </div>

        {isLoading ? (
          <Spinner />
        ) : !rulesData?.items?.length ? (
          <EmptyState icon="☰" message="매매 원칙이 없습니다" description="시드 데이터가 로드되지 않았습니다" />
        ) : (
          <div className="divide-y divide-border">
            {rulesData.items.map((rule) => {
              const typeStyle = RULE_TYPE[rule.ruleType] ?? RULE_TYPE.general;
              return (
                <div
                  key={rule.id}
                  className={`flex items-center gap-4 px-4 md:px-5 py-4 transition-opacity ${
                    !rule.isActive ? "opacity-50" : ""
                  }`}
                >
                  {/* Priority indicator */}
                  <div className="w-6 h-6 rounded-md bg-elevated flex items-center justify-center shrink-0">
                    <span className="text-[11px] num text-tx-3 font-semibold">{rule.priority}</span>
                  </div>

                  {/* Rule info */}
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5 mb-0.5">
                      <span className="text-sm font-medium">{rule.name}</span>
                      <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-md ${typeStyle.color}`}>
                        {typeStyle.label}
                      </span>
                    </div>
                    <p className="text-xs text-tx-3 truncate">{buildRuleDescription(rule, activeExitRules)}</p>
                  </div>

                  {/* Toggle */}
                  <Toggle
                    checked={rule.isActive}
                    onChange={() =>
                      toggleMutation.mutate({ id: rule.id, isActive: !rule.isActive })
                    }
                    disabled={toggleMutation.isPending}
                  />
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 거래 환경 (readonly) */}
      <div className="ui-card animate-in delay-2">
        <div className="px-4 md:px-5 py-3 border-b border-border flex items-center justify-between">
          <span className="text-sm font-semibold text-tx-2">거래 환경</span>
          <span className="flex items-center gap-1 text-[11px] text-tx-3">
            <Lock size={11} />
            읽기 전용
          </span>
        </div>

        <div className="divide-y divide-border">
          {allEnvItems.map((item) => (
            <div
              key={item.label}
              className="flex items-center gap-4 px-4 md:px-5 py-4 opacity-80"
            >
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 mb-0.5">
                  <span className="text-sm text-tx-2">{item.label}</span>
                  <div className="group relative">
                    <Info size={12} className="text-tx-3 cursor-help" />
                    <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 px-2.5 py-1.5 text-[11px] text-tx-2 bg-elevated border border-border rounded-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-10">
                      {item.desc}
                    </div>
                  </div>
                </div>
              </div>
              <span className="num text-sm font-medium text-tx-2">{item.value}</span>
            </div>
          ))}
        </div>
      </div>

      <div className="ui-card animate-in delay-3">
        <div className="px-4 md:px-5 py-3 border-b border-border flex items-center justify-between">
          <span className="text-sm font-semibold text-tx-2">초기화</span>
          <span className="text-[11px] text-tx-3">영향 범위를 명시한 관리자 작업</span>
        </div>
        <div className="px-4 md:px-5 py-4 flex flex-col md:flex-row md:items-center md:justify-between gap-3">
          <div>
            <p className="text-sm text-tx-2">전략 설정 + 매매 원칙 기본값 복원</p>
            <p className="text-xs text-tx-3 mt-1">
              현재 버튼은 전략 설정 페이지의 전략/리스크 설정과 이 페이지의 매매 원칙을 서버 기본값으로 되돌립니다.
              거래 환경의 읽기 전용 값이나 환경변수 자체는 변경하지 않습니다.
            </p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            disabled={resetMutation.isPending}
            onClick={() => {
              if (window.confirm("매매 원칙과 전략/리스크 설정을 서버 기본값으로 복원하시겠습니까? 읽기 전용 거래 환경 값은 변경되지 않습니다.")) {
                resetMutation.mutate();
              }
            }}
          >
            <RotateCcw size={13} />
            {resetMutation.isPending ? "초기화 중..." : "전략/원칙 기본값 복원"}
          </Button>
        </div>
      </div>
    </div>
  );
}
