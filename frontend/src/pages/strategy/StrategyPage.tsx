import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import { settingApi } from "@/entities/setting/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import type { TradingRule } from "@/entities/setting/model";
import { Badge } from "@/shared/ui/Badge";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Toggle } from "@/shared/ui/Toggle";
import { Button } from "@/shared/ui/Button";
import { Pencil, Check, Zap, TrendingUp, Shield, Crosshair, Lock, Info, RotateCcw } from "lucide-react";

// ── 탭 ──────────────────────────────────────────────────────────
const TABS = [
  { key: "strategy", label: "매매 전략" },
  { key: "risk", label: "리스크 / 매매 원칙" },
  { key: "env", label: "거래 환경" },
] as const;

type TabKey = (typeof TABS)[number]["key"];

// ── 전략 가이드 ──────────────────────────────────────────────────
type StrategyGuide = { summary: string; buyTiming: string; holdTiming: string; sellTiming: string };

function getStrategyGuide(config: StrategyConfig): StrategyGuide {
  const cfg = config.config as Record<string, any>;
  const strategyType = String(cfg.strategyType || cfg.strategy_type || "default");
  const guide = cfg.guide || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};

  let fallback: StrategyGuide;
  if (strategyType.includes("swing")) {
    const sl = cfg.stopLossPct ?? cfg.stop_loss_pct ?? -0.05;
    const tp = cfg.takeProfitPct ?? cfg.take_profit_pct ?? 0.10;
    const md = cfg.maxHoldDays ?? cfg.max_hold_days ?? 10;
    fallback = {
      summary: "DART 공시를 AI가 분석하여 1~2주 보유 스윙 매매를 수행합니다.",
      buyTiming: `16시에 공시 수집 → AI 30점 만점 점수화 → ${cfg.minAiScore ?? cfg.min_ai_score ?? 18}점 이상 다음 날 09:45에 매수`,
      holdTiming: "매일 14시에 보유 종목의 손절/익절/기간만료 조건 체크",
      sellTiming: `손절 ${(sl * 100).toFixed(0)}% / 익절 +${(tp * 100).toFixed(0)}% / 최대 ${md}거래일`,
    };
  } else if (strategyType.includes("scalp")) {
    const minSig = cfg.minSignalCount ?? cfg.min_signal_count ?? 2;
    const tpPct = exitRules.takeProfitPct ?? exitRules.take_profit_pct;
    const maxMin = exitRules.maxHoldMinutes ?? exitRules.max_hold_minutes;
    fallback = {
      summary: `1분봉 기반 단기 스캘핑. ${minSig}개 이상 지표 동의 시 진입.`,
      buyTiming: `RSI, MACD, VWAP, 거래량 신호가 동시에 강해질 때 매수`,
      holdTiming: "손절/익절/트레일링 청산 규칙을 우선 적용",
      sellTiming: `익절 ${tpPct ? `${(tpPct * 100).toFixed(1)}%` : "-"} / 최대 보유 ${maxMin ?? "-"}분`,
    };
  } else {
    fallback = {
      summary: "추세 추종 전략. 여러 지표가 같은 방향일 때 진입.",
      buyTiming: "다중 지표 매수 방향 확인 시 진입",
      holdTiming: "규칙 기반 청산을 우선 적용",
      sellTiming: "손절/익절/장마감 청산 규칙에 따라 매도",
    };
  }
  return {
    summary: guide.summary || fallback.summary,
    buyTiming: guide.buyTiming || fallback.buyTiming,
    holdTiming: guide.holdTiming || fallback.holdTiming,
    sellTiming: guide.sellTiming || fallback.sellTiming,
  };
}

// ── 타입 아이콘 ──────────────────────────────────────────────────
function StrategyTypeIcon({ type, active }: { type: string; active: boolean }) {
  const cls = active ? "text-gold" : "text-tx-3";
  if (type.includes("scalp")) return <Zap size={15} className={cls} />;
  if (type.includes("swing")) return <TrendingUp size={15} className={cls} />;
  return <Crosshair size={15} className={cls} />;
}

// ── 매매 원칙 설명 ───────────────────────────────────────────────
const RULE_TYPE: Record<string, { label: string; color: string }> = {
  risk:      { label: "리스크", color: "text-red bg-red/10" },
  position:  { label: "포지션", color: "text-amber bg-amber/10" },
  indicator: { label: "지표",   color: "text-gold bg-gold/10" },
  general:   { label: "일반",   color: "text-tx-3 bg-elevated" },
};

function buildRuleDescription(rule: TradingRule): string {
  const cfg = rule.ruleConfig;
  switch (rule.name) {
    case "기본 손절 규칙":
      return `ATR×${cfg.stop_loss_atr_multiplier ?? cfg.stopLossAtrMultiplier} 기반 동적 손절. 최대 ${(((cfg.max_stop_loss_pct ?? cfg.maxStopLossPct) as number) * 100).toFixed(1)}% 제한.`;
    case "일일 거래 제한":
      return `일일 최대 ${cfg.daily_max_trades ?? cfg.dailyMaxTrades}건, 최대 주문금액 ${(((cfg.daily_max_order_amount ?? cfg.dailyMaxOrderAmount) as number) / 10000).toLocaleString()}만원 제한.`;
    case "포지션 크기 제한":
      return `종목당 최대 총자산의 ${(((cfg.max_position_ratio ?? cfg.maxPositionRatio) as number) * 100).toFixed(0)}% 투자. 연속 손실 ${cfg.max_consecutive_losses ?? cfg.maxConsecutiveLosses}회 시 거래 중단.`;
    case "RSI 과매수/과매도":
      return `RSI ${cfg.period}기간, 과매도 ${cfg.oversold} 매수, 과매수 ${cfg.overbought} 매도 신호.`;
    case "거래량 급증 감지":
      return `${cfg.ma_period ?? cfg.maPeriod}일 평균 대비 ${cfg.threshold}배 이상 급증 시 매수 신호.`;
    default:
      return rule.description ?? "";
  }
}

// ══════════════════════════════════════════════════════════════════
//  메인 페이지
// ══════════════════════════════════════════════════════════════════
export function Component() {
  const [tab, setTab] = useState<TabKey>("strategy");
  const [editTarget, setEditTarget] = useState<StrategyConfig | null>(null);
  const queryClient = useQueryClient();

  const { data: configs, isLoading: configLoading } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });

  const { data: rulesData, isLoading: rulesLoading } = useQuery({
    queryKey: ["trading-rules"],
    queryFn: () => settingApi.getTradingRules().then((r) => r.data),
  });

  const { data: engineParams } = useQuery({
    queryKey: ["engine-params"],
    queryFn: () => settingApi.getEngineParams().then((r) => r.data),
  });

  const activateMutation = useMutation({
    mutationFn: (id: string) => strategyApi.update(id, { isActive: true }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategy-configs"] }),
  });

  const toggleRiskMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) => strategyApi.update(id, { isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategy-configs"] }),
  });

  const toggleRuleMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) => settingApi.updateTradingRule(id, { isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["trading-rules"] }),
  });

  const resetMutation = useMutation({
    mutationFn: () => settingApi.resetDefaults(),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["trading-rules"] });
      queryClient.invalidateQueries({ queryKey: ["strategy-configs"] });
      queryClient.invalidateQueries({ queryKey: ["engine-params"] });
    },
  });

  const strategies = configs?.filter((c) => c.category === "strategy") ?? [];
  const risks = configs?.filter((c) => c.category === "risk") ?? [];
  const riskConfig = risks.find((c) => c.isActive)?.config as Record<string, any> | undefined;

  const isLoading = configLoading || rulesLoading;

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">전략 설정</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">매매 전략, 리스크, 매매 원칙을 한 곳에서 관리</p>
      </div>

      {/* 탭 바 */}
      <div className="flex gap-1 bg-bg rounded-lg p-1 animate-in delay-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${
              tab === t.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {isLoading ? <Spinner size="lg" /> : (
        <>
          {/* ── 탭 1: 매매 전략 ─────────────────────────── */}
          {tab === "strategy" && (
            <section className="space-y-3 animate-in">
              {strategies.length === 0 ? (
                <div className="ui-card"><EmptyState icon="📈" message="전략이 없습니다" /></div>
              ) : strategies.map((cfg) => (
                <StrategyCard
                  key={cfg.id}
                  config={cfg}
                  onActivate={() => activateMutation.mutate(cfg.id)}
                  onEdit={() => setEditTarget(cfg)}
                  isActivating={activateMutation.isPending}
                />
              ))}
            </section>
          )}

          {/* ── 탭 2: 리스크 / 매매 원칙 ────────────────── */}
          {tab === "risk" && (
            <section className="space-y-4 animate-in">
              {/* 리스크 설정 */}
              <div>
                <h2 className="text-sm font-semibold text-tx-2 mb-3">리스크 관리</h2>
                <div className="grid gap-3">
                  {risks.map((cfg) => (
                    <RiskCard
                      key={cfg.id}
                      config={cfg}
                      onToggle={() => toggleRiskMutation.mutate({ id: cfg.id, isActive: !cfg.isActive })}
                      onEdit={() => setEditTarget(cfg)}
                      isToggling={toggleRiskMutation.isPending}
                    />
                  ))}
                </div>
              </div>

              {/* 매매 원칙 */}
              <div className="ui-card">
                <div className="px-4 md:px-5 py-3 border-b border-border flex items-center justify-between">
                  <span className="text-sm font-semibold text-tx-2">매매 원칙</span>
                  <span className="text-xs text-tx-3">
                    활성 <span className="num text-tx-2">{rulesData?.items.filter((r) => r.isActive).length ?? 0}</span>
                    <span className="mx-1 opacity-30">/</span>
                    전체 <span className="num text-tx-2">{rulesData?.items?.length ?? 0}</span>
                  </span>
                </div>
                {!rulesData?.items?.length ? (
                  <EmptyState icon="☰" message="매매 원칙이 없습니다" />
                ) : (
                  <div className="divide-y divide-border">
                    {rulesData.items.map((rule) => {
                      const typeStyle = RULE_TYPE[rule.ruleType] ?? RULE_TYPE.general;
                      return (
                        <div key={rule.id} className={`flex items-center gap-4 px-4 md:px-5 py-4 transition-opacity ${!rule.isActive ? "opacity-50" : ""}`}>
                          <div className="w-6 h-6 rounded-md bg-elevated flex items-center justify-center shrink-0">
                            <span className="text-[11px] num text-tx-3 font-semibold">{rule.priority}</span>
                          </div>
                          <div className="flex-1 min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5 mb-0.5">
                              <span className="text-sm font-medium">{rule.name}</span>
                              <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-md ${typeStyle.color}`}>{typeStyle.label}</span>
                            </div>
                            <p className="text-xs text-tx-3 truncate">{buildRuleDescription(rule)}</p>
                          </div>
                          <Toggle checked={rule.isActive} onChange={() => toggleRuleMutation.mutate({ id: rule.id, isActive: !rule.isActive })} disabled={toggleRuleMutation.isPending} />
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </section>
          )}

          {/* ── 탭 3: 거래 환경 ─────────────────────────── */}
          {tab === "env" && (
            <section className="space-y-4 animate-in">
              <EnvSection engineParams={engineParams} riskConfig={riskConfig} />
              {/* 초기화 */}
              <div className="ui-card">
                <div className="px-4 md:px-5 py-3 border-b border-border">
                  <span className="text-sm font-semibold text-tx-2">초기화</span>
                </div>
                <div className="px-4 md:px-5 py-4 flex flex-col md:flex-row md:items-center md:justify-between gap-3">
                  <div>
                    <p className="text-sm text-tx-2">전략 + 리스크 + 매매 원칙 기본값 복원</p>
                    <p className="text-xs text-tx-3 mt-1">모든 전략/리스크 설정과 매매 원칙을 서버 기본값으로 되돌립니다.</p>
                  </div>
                  <Button variant="ghost" size="sm" disabled={resetMutation.isPending} onClick={() => {
                    if (window.confirm("모든 설정을 기본값으로 복원하시겠습니까?")) resetMutation.mutate();
                  }}>
                    <RotateCcw size={13} />
                    {resetMutation.isPending ? "초기화 중..." : "기본값 복원"}
                  </Button>
                </div>
              </div>
            </section>
          )}
        </>
      )}

      {editTarget && (
        <Modal title={`${editTarget.displayName} 수정`} onClose={() => setEditTarget(null)} size="xl">
          <EditForm config={editTarget} onClose={() => setEditTarget(null)} />
        </Modal>
      )}
    </div>
  );
}

// ── 거래 환경 섹션 ───────────────────────────────────────────────
function EnvSection({ engineParams, riskConfig }: { engineParams: any; riskConfig?: Record<string, any> }) {
  const items = [
    { label: "전략 평가 쿨다운", value: `${engineParams?.evalCooldownSec ?? 30}초`, desc: "동일 종목 전략 평가 최소 간격" },
    { label: "시초가 대기", value: `${engineParams?.marketOpenBufferMin ?? 30}분`, desc: "장 시작 후 신규 진입 대기" },
    { label: "AI 최소 신뢰도", value: `${(((engineParams as any)?.minConfidence ?? 0.5) * 100).toFixed(0)}%`, desc: "이하면 매매 신호 무시" },
    { label: "매매 수수료", value: `${((engineParams?.commissionRate ?? 0.00015) * 100).toFixed(3)}%`, desc: "매수·매도 양방향" },
    { label: "매도 세금", value: `${((engineParams?.taxRate ?? 0.0018) * 100).toFixed(2)}%`, desc: "증권거래세" },
  ];
  if (riskConfig) {
    items.push(
      { label: "최대 보유 종목", value: `${riskConfig.maxConcurrentHoldings ?? riskConfig.max_concurrent_holdings ?? "-"}개`, desc: "동시 보유 가능 최대 종목 수" },
      { label: "일일 최대 거래", value: `${riskConfig.dailyMaxTrades ?? riskConfig.daily_max_trades ?? "-"}건`, desc: "하루 최대 거래 건수" },
      { label: "일일 주문 한도", value: `${(((riskConfig.dailyMaxOrderAmount ?? riskConfig.daily_max_order_amount ?? 0) as number) / 10000).toLocaleString()}만원`, desc: "하루 최대 주문 금액" },
      { label: "일일 손실률 한도", value: `${(((riskConfig.dailyMaxLossRate ?? riskConfig.daily_max_loss_rate ?? 0) as number) * 100).toFixed(1)}%`, desc: "일일 최대 허용 손실률" },
      { label: "동일 종목 간격", value: `${riskConfig.minOrderIntervalSec ?? riskConfig.min_order_interval_sec ?? "-"}초`, desc: "같은 종목 재주문 최소 대기" },
    );
  }

  return (
    <div className="ui-card">
      <div className="px-4 md:px-5 py-3 border-b border-border flex items-center justify-between">
        <span className="text-sm font-semibold text-tx-2">거래 환경</span>
        <span className="flex items-center gap-1 text-[11px] text-tx-3"><Lock size={11} />읽기 전용</span>
      </div>
      <div className="divide-y divide-border">
        {items.map((item) => (
          <div key={item.label} className="flex items-center gap-4 px-4 md:px-5 py-3 opacity-80">
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-sm text-tx-2">{item.label}</span>
                <div className="group relative">
                  <Info size={12} className="text-tx-3 cursor-help" />
                  <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 px-2.5 py-1.5 text-[11px] text-tx-2 bg-elevated border border-border rounded-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-10">{item.desc}</div>
                </div>
              </div>
            </div>
            <span className="num text-sm font-medium text-tx-2">{item.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── 매매 전략 카드 ───────────────────────────────────────────────
function StrategyCard({ config, onActivate, onEdit, isActivating }: {
  config: StrategyConfig; onActivate: () => void; onEdit: () => void; isActivating: boolean;
}) {
  const cfg = config.config as Record<string, any>;
  const strategyType = cfg.strategyType || cfg.strategy_type || "default";
  const guide = getStrategyGuide(config);

  // 공통 파라미터 추출
  const params = extractDisplayParams(cfg, strategyType);

  return (
    <div className={`ui-card overflow-hidden ${config.isActive ? "border-gold/30" : ""}`}>
      {config.isActive && <div className="h-px bg-gradient-to-r from-transparent via-gold to-transparent opacity-60" />}
      <div className="p-5">
        {/* Header */}
        <div className="flex items-start gap-3 mb-4">
          <div className={`mt-0.5 w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${config.isActive ? "bg-gold/10" : "bg-elevated"}`}>
            <StrategyTypeIcon type={strategyType} active={config.isActive} />
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold text-sm">{config.displayName}</h3>
              {config.isActive ? <Badge variant="info">사용 중</Badge> : <Badge variant="default">미사용</Badge>}
            </div>
            <p className="text-[10px] text-tx-3 mt-0.5">{guide.summary}</p>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <button onClick={onEdit} className="h-7 px-2.5 flex items-center gap-1.5 text-xs text-tx-3 hover:text-tx hover:bg-elevated rounded-lg transition-colors">
              <Pencil size={12} />수정
            </button>
            {!config.isActive && (
              <button onClick={onActivate} disabled={isActivating} className="h-7 px-3 flex items-center gap-1.5 text-xs bg-gold/10 text-gold hover:bg-gold/20 rounded-lg transition-colors disabled:opacity-40 font-medium">
                <Check size={12} />{isActivating ? "변경 중" : "선택"}
              </button>
            )}
          </div>
        </div>

        {/* 파라미터 그리드 */}
        {params.length > 0 && (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-1.5 mb-4">
            {params.map((p) => <Stat key={p.label} label={p.label} value={p.value} />)}
          </div>
        )}

        {/* 전략 설명 */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
          <Stat label="매수 타이밍" value={guide.buyTiming} multiline />
          <Stat label="홀딩 기준" value={guide.holdTiming} multiline />
          <Stat label="매도 타이밍" value={guide.sellTiming} multiline />
        </div>
      </div>
    </div>
  );
}

// ── 전략별 파라미터 추출 ─────────────────────────────────────────
function extractDisplayParams(cfg: Record<string, any>, strategyType: string): { label: string; value: string }[] {
  const params: { label: string; value: string }[] = [];
  const get = (k1: string, k2: string) => cfg[k1] ?? cfg[k2];

  // 공통
  params.push({ label: "전략 타입", value: strategyType });

  if (strategyType.includes("swing")) {
    // 스윙 전용
    const sl = get("stopLossPct", "stop_loss_pct"); if (sl != null) params.push({ label: "손절", value: `${(sl * 100).toFixed(1)}%` });
    const tp = get("takeProfitPct", "take_profit_pct"); if (tp != null) params.push({ label: "익절", value: `+${(tp * 100).toFixed(1)}%` });
    const ptp = get("partialTakeProfitPct", "partial_take_profit_pct"); if (ptp != null) params.push({ label: "분할 익절", value: `+${(ptp * 100).toFixed(1)}%` });
    const md = get("maxHoldDays", "max_hold_days"); if (md != null) params.push({ label: "최대 보유", value: `${md}거래일` });
    const nrd = get("noReactionDays", "no_reaction_days"); if (nrd != null) params.push({ label: "무반응 정리", value: `${nrd}거래일` });
    const mh = get("maxHoldings", "max_holdings"); if (mh != null) params.push({ label: "최대 보유종목", value: `${mh}개` });
    const ms = get("minAiScore", "min_ai_score"); if (ms != null) params.push({ label: "최소 AI점수", value: `${ms}/30` });
    const gl = get("gapLimitPct", "gap_limit_pct"); if (gl != null) params.push({ label: "갭 한도", value: `${(gl * 100).toFixed(0)}%` });
    const pr = get("positionRatio", "position_ratio"); if (pr != null) params.push({ label: "투자 비율", value: `${(pr * 100).toFixed(0)}%` });
  } else {
    // 스캘핑/기타
    const minSig = get("minSignalCount", "min_signal_count"); if (minSig != null) params.push({ label: "최소 신호", value: `${minSig}개` });
    const minData = get("minDataLength", "min_data_length"); if (minData != null) params.push({ label: "최소 데이터", value: `${minData}개` });

    const indicators = cfg.indicators || {};
    if (Object.keys(indicators).length > 0) params.push({ label: "지표", value: Object.keys(indicators).join(", ") });

    const exitRules = cfg.exitRules || cfg.exit_rules || {};
    const slAtr = exitRules.stopLossAtrMultiplier ?? exitRules.stop_loss_atr_multiplier; if (slAtr != null) params.push({ label: "손절 ATR", value: `×${slAtr}` });
    const etpPct = exitRules.takeProfitPct ?? exitRules.take_profit_pct; if (etpPct != null) params.push({ label: "익절", value: `+${(etpPct * 100).toFixed(1)}%` });
    const maxSl = exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct; if (maxSl != null) params.push({ label: "최대 손절", value: `${(maxSl * 100).toFixed(1)}%` });
    const trail = exitRules.trailingStopEnabled ?? exitRules.trailing_stop_enabled; if (trail != null) params.push({ label: "트레일링", value: trail ? "ON" : "OFF" });
    const maxMin = exitRules.maxHoldMinutes ?? exitRules.max_hold_minutes; if (maxMin != null) params.push({ label: "최대 보유", value: `${maxMin}분` });
  }

  return params;
}

// ── 리스크 카드 ──────────────────────────────────────────────────
function RiskCard({ config, onToggle, onEdit, isToggling }: {
  config: StrategyConfig; onToggle: () => void; onEdit: () => void; isToggling: boolean;
}) {
  const cfg = config.config as Record<string, any>;
  return (
    <div className="ui-card p-5">
      <div className="flex items-center gap-3">
        <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${config.isActive ? "bg-green/10" : "bg-elevated"}`}>
          <Shield size={15} className={config.isActive ? "text-green" : "text-tx-3"} />
        </div>
        <div className="flex-1 min-w-0">
          <h3 className="font-semibold text-sm">{config.displayName}</h3>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          <button onClick={onEdit} className="h-7 px-2.5 flex items-center gap-1.5 text-xs text-tx-3 hover:text-tx hover:bg-elevated rounded-lg transition-colors"><Pencil size={12} />수정</button>
          <Toggle checked={config.isActive} onChange={onToggle} disabled={isToggling} />
        </div>
      </div>
      {Object.keys(cfg).length > 0 && (
        <div className="mt-3 grid grid-cols-2 md:grid-cols-3 gap-1.5">
          {Object.entries(cfg).map(([key, val]) => <Stat key={key} label={key.replace(/_/g, " ")} value={String(val)} />)}
        </div>
      )}
    </div>
  );
}

// ── Stat 셀 ──────────────────────────────────────────────────────
function Stat({ label, value, multiline = false }: { label: string; value: string | number; multiline?: boolean }) {
  return (
    <div className="py-1.5 px-2.5 rounded-md bg-bg">
      <p className="text-[10px] text-tx-3 mb-0.5">{label}</p>
      <p className={`text-sm font-medium ${multiline ? "leading-5 whitespace-pre-line break-words" : "num"}`}>{value}</p>
    </div>
  );
}

// ── JSON 편집 폼 ─────────────────────────────────────────────────
function EditForm({ config, onClose }: { config: StrategyConfig; onClose: () => void }) {
  const [json, setJson] = useState(JSON.stringify(config.config, null, 2));
  const [err, setErr] = useState("");
  const isStrategy = config.category === "strategy";
  const initialGuide = isStrategy ? getStrategyGuide(config) : null;
  const [summary, setSummary] = useState(initialGuide?.summary ?? "");
  const [buyTiming, setBuyTiming] = useState(initialGuide?.buyTiming ?? "");
  const [holdTiming, setHoldTiming] = useState(initialGuide?.holdTiming ?? "");
  const [sellTiming, setSellTiming] = useState(initialGuide?.sellTiming ?? "");
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (c: Record<string, unknown>) => strategyApi.update(config.id, { config: c as any }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); onClose(); },
  });
  const save = () => {
    try {
      const parsed = JSON.parse(json) as Record<string, unknown>;
      if (isStrategy) parsed.guide = { summary, buyTiming, holdTiming, sellTiming };
      setErr(""); m.mutate(parsed);
    } catch { setErr("유효한 JSON 형식이 아닙니다."); }
  };
  return (
    <div className="space-y-4">
      {isStrategy && (
        <div className="grid gap-3">
          <div><p className="text-sm font-medium mb-1">전략 개요</p><textarea className="ui-input min-h-16 resize-y" value={summary} onChange={(e) => setSummary(e.target.value)} /></div>
          <div><p className="text-sm font-medium mb-1">매수 타이밍</p><textarea className="ui-input min-h-16 resize-y" value={buyTiming} onChange={(e) => setBuyTiming(e.target.value)} /></div>
          <div><p className="text-sm font-medium mb-1">홀딩 기준</p><textarea className="ui-input min-h-16 resize-y" value={holdTiming} onChange={(e) => setHoldTiming(e.target.value)} /></div>
          <div><p className="text-sm font-medium mb-1">매도 타이밍</p><textarea className="ui-input min-h-16 resize-y" value={sellTiming} onChange={(e) => setSellTiming(e.target.value)} /></div>
        </div>
      )}
      <div>
        <p className="text-sm font-medium mb-1">설정 JSON</p>
        <textarea className="ui-input h-80 font-mono text-xs resize-none" value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} />
      </div>
      {err && <p className="text-sm text-red">{err}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>취소</Button>
        <Button onClick={save} disabled={m.isPending}>{m.isPending ? "저장 중..." : "저장"}</Button>
      </div>
    </div>
  );
}
