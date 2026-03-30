import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import { Badge } from "@/shared/ui/Badge";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Toggle } from "@/shared/ui/Toggle";
import { Button } from "@/shared/ui/Button";
import { Pencil, Check, Zap, TrendingUp, Shield, Crosshair } from "lucide-react";

type StrategyGuide = {
  summary: string;
  buyTiming: string;
  holdTiming: string;
  sellTiming: string;
};

function getStrategyGuide(config: StrategyConfig): StrategyGuide {
  const cfg = config.config as Record<string, any>;
  const strategyType = String(cfg.strategyType || cfg.strategy_type || "default");
  const guide = cfg.guide || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};
  const minSignals = cfg.minSignalCount ?? cfg.min_signal_count ?? 2;
  const minData = cfg.minDataLength ?? cfg.min_data_length ?? "-";
  const takeProfitPct = exitRules.takeProfitPct ?? exitRules.take_profit_pct;
  const maxStopLossPct = exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct;
  const maxHoldMinutes = exitRules.maxHoldMinutes ?? exitRules.max_hold_minutes;

  let fallback: StrategyGuide;
  if (strategyType.includes("scalp")) {
    fallback = {
      summary: `단기 모멘텀 스캘핑 전략입니다. 1분봉 기준으로 ${minSignals}개 이상 지표가 같은 방향을 보일 때 진입을 검토합니다.`,
      buyTiming: `RSI, MACD, VWAP, 거래량 신호가 동시에 강해질 때 매수를 검토합니다. 최소 ${minData}개의 데이터가 쌓여야 판단합니다.`,
      holdTiming: "보유 중에는 신규 진입 AI보다 손절, 익절, 트레일링 같은 청산 규칙을 우선 적용합니다.",
      sellTiming: `기본적으로 익절 ${takeProfitPct ? `${(takeProfitPct * 100).toFixed(1)}%` : "조건 충족 시"} / 최대 손절 ${maxStopLossPct ? `${(maxStopLossPct * 100).toFixed(1)}%` : "설정값"} 기준으로 정리하며, 최대 ${maxHoldMinutes ?? "-"}분 보유합니다.`,
    };
  } else if (strategyType.includes("swing")) {
    const stopLoss = cfg.stopLossPct ?? cfg.stop_loss_pct ?? -0.05;
    const takeProfit = cfg.takeProfitPct ?? cfg.take_profit_pct ?? 0.10;
    const maxDays = cfg.maxHoldDays ?? cfg.max_hold_days ?? 10;
    fallback = {
      summary: "DART 공시(잠정실적, 수주, 자사주 매입 등)를 AI가 분석하여 1~2주 보유 스윙 매매를 수행합니다.",
      buyTiming: "장 종료 후 16시에 당일 공시를 수집하고 AI가 25점 만점으로 점수화합니다. 18점 이상 종목을 다음 날 09:35에 매수합니다.",
      holdTiming: "매일 14시에 보유 종목의 현재가를 확인하여 손절/익절/기간만료 조건을 체크합니다.",
      sellTiming: `손절 ${(stopLoss * 100).toFixed(0)}% / 익절 +${(takeProfit * 100).toFixed(0)}% / 최대 보유 ${maxDays}거래일 중 하나에 해당하면 매도합니다.`,
    };
  } else {
    fallback = {
      summary: `중장기 추세 추종 전략입니다. 여러 지표가 같은 방향일 때만 진입해 불필요한 매매를 줄입니다.`,
      buyTiming: `이동평균, RSI, MACD, 볼린저밴드 중 ${minSignals}개 이상이 매수 방향일 때 진입합니다.`,
      holdTiming: "단기 노이즈보다 추세 지속 여부를 우선 보며, 보유 중에는 규칙 기반 청산을 따릅니다.",
      sellTiming: "손절, 익절, 장마감 청산 규칙에 따라 매도합니다.",
    };
  }

  return {
    summary: guide.summary || fallback.summary,
    buyTiming: guide.buyTiming || fallback.buyTiming,
    holdTiming: guide.holdTiming || fallback.holdTiming,
    sellTiming: guide.sellTiming || fallback.sellTiming,
  };
}

// ── 전략 타입별 아이콘 ──────────────────────────────────────────
function StrategyTypeIcon({ type, active }: { type: string; active: boolean }) {
  const cls = active ? "text-gold" : "text-tx-3";
  if (type.includes("scalp")) return <Zap size={15} className={cls} />;
  if (type.includes("swing")) return <TrendingUp size={15} className={cls} />;
  return <Crosshair size={15} className={cls} />;
}

export function Component() {
  const [editTarget, setEditTarget] = useState<StrategyConfig | null>(null);
  const queryClient = useQueryClient();

  const { data: configs, isLoading } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });

  const activateMutation = useMutation({
    mutationFn: (id: string) => strategyApi.update(id, { isActive: true }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategy-configs"] }),
  });

  const toggleRiskMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) => strategyApi.update(id, { isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategy-configs"] }),
  });

  if (isLoading) return <Spinner size="lg" />;

  const strategies = configs?.filter((c) => c.category === "strategy") ?? [];
  const risks = configs?.filter((c) => c.category === "risk") ?? [];

  return (
    <div className="space-y-4 md:space-y-6">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">전략 설정</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">매매 전략과 리스크 관리 설정</p>
      </div>

      {/* 매매 전략 — 단일 선택 */}
      <section className="animate-in delay-1">
        <h2 className="text-sm font-semibold text-tx-2 mb-3">
          매매 전략
          <span className="text-tx-3 font-normal ml-2">— 하나만 선택</span>
        </h2>
        <div className="grid gap-3">
          {strategies.length === 0 ? (
            <div className="ui-card">
              <EmptyState icon="📈" message="전략이 없습니다" description="전략 설정이 로드되지 않았습니다" />
            </div>
          ) : (
            strategies.map((cfg) => (
              <StrategyCard
                key={cfg.id}
                config={cfg}
                onActivate={() => activateMutation.mutate(cfg.id)}
                onEdit={() => setEditTarget(cfg)}
                isActivating={activateMutation.isPending}
              />
            ))
          )}
        </div>
      </section>

      {/* 리스크 관리 — 독립 토글 */}
      <section className="animate-in delay-2">
        <h2 className="text-sm font-semibold text-tx-2 mb-3">리스크 관리</h2>
        <div className="grid gap-3">
          {risks.length === 0 ? (
            <div className="ui-card">
              <EmptyState icon="🛡️" message="리스크 설정이 없습니다" description="리스크 관리 설정이 로드되지 않았습니다" />
            </div>
          ) : (
            risks.map((cfg) => (
              <RiskCard
                key={cfg.id}
                config={cfg}
                onToggle={() => toggleRiskMutation.mutate({ id: cfg.id, isActive: !cfg.isActive })}
                onEdit={() => setEditTarget(cfg)}
                isToggling={toggleRiskMutation.isPending}
              />
            ))
          )}
        </div>
      </section>

      {editTarget && (
        <Modal title={`${editTarget.displayName} 수정`} onClose={() => setEditTarget(null)} size="xl">
          <EditForm config={editTarget} onClose={() => setEditTarget(null)} />
        </Modal>
      )}
    </div>
  );
}

// ── 매매 전략 카드 ─────────────────────────────────────────────
function StrategyCard({
  config, onActivate, onEdit, isActivating,
}: {
  config: StrategyConfig;
  onActivate: () => void;
  onEdit: () => void;
  isActivating: boolean;
}) {
  const cfg = config.config as Record<string, any>;
  const strategyType = cfg.strategyType || cfg.strategy_type || "default";
  const indicators = cfg.indicators || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};
  const screener = cfg.screener || cfg.screener_config || null;
  const guide = getStrategyGuide(config);

  return (
    <div className={`ui-card overflow-hidden ${config.isActive ? "border-gold/30" : ""}`}>
      {/* Active 상태 — 상단 강조선 */}
      {config.isActive && (
        <div className="h-px bg-gradient-to-r from-transparent via-gold to-transparent opacity-60" />
      )}

      <div className="p-5">
        {/* Header */}
        <div className="flex items-start gap-3 mb-4">
          {/* 타입 아이콘 */}
          <div className={`mt-0.5 w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${
            config.isActive ? "bg-gold/10" : "bg-elevated"
          }`}>
            <StrategyTypeIcon type={strategyType} active={config.isActive} />
          </div>

          {/* 이름 + 상태 */}
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold text-sm">{config.displayName}</h3>
              {config.isActive ? (
                <Badge variant="info">사용 중</Badge>
              ) : (
                <Badge variant="default">미사용</Badge>
              )}
            </div>
            <p className="text-[11px] text-tx-3 mt-0.5 num">
              {strategyType} · 지표 {Object.keys(indicators).length}개
            </p>
            <p className="text-[10px] text-tx-3 mt-0.5">
              {strategyType.includes("scalp")
                ? "단기매매 · 1분봉 · 지표 기반 진입 · AI 예외 차단"
                : strategyType.includes("swing")
                ? "공시 기반 · 1~2주 보유 · AI 공시 분석 · DART 연동"
                : "중장기 · 추세 추종 · 다중 지표"}
            </p>
          </div>

          {/* 액션 버튼 */}
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              onClick={onEdit}
              className="h-7 px-2.5 flex items-center gap-1.5 text-xs text-tx-3 hover:text-tx hover:bg-elevated rounded-lg transition-colors"
            >
              <Pencil size={12} />
              수정
            </button>
            {!config.isActive && (
              <button
                onClick={onActivate}
                disabled={isActivating}
                className="h-7 px-3 flex items-center gap-1.5 text-xs bg-gold/10 text-gold hover:bg-gold/20 rounded-lg transition-colors disabled:opacity-40 font-medium"
              >
                <Check size={12} />
                {isActivating ? "변경 중" : "선택"}
              </button>
            )}
          </div>
        </div>

        {/* 핵심 지표 */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5 mb-4">
          <Stat label="전략 타입" value={strategyType} />
          <Stat label="최소 신호" value={cfg.minSignalCount ?? cfg.min_signal_count ?? "-"} />
          <Stat label="최소 데이터" value={cfg.minDataLength ?? cfg.min_data_length ?? "-"} />
          <Stat label="지표 수" value={`${Object.keys(indicators).length}개`} />
        </div>

        {/* 지표 태그 */}
        {Object.keys(indicators).length > 0 && (
          <div className="mb-4">
            <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-2">지표</p>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(indicators).map(([name, params]: [string, any]) => (
                <span key={name} className="px-2 py-1 text-xs bg-bg rounded-md">
                  <span className="text-gold">{name}</span>
                  <span className="text-tx-3 ml-1">
                    {Object.entries(params).map(([k, v]) => `${k}:${v}`).join(" ")}
                  </span>
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="mb-4">
          <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-2">전략 설명</p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
            <Stat label="전략 개요" value={guide.summary} multiline />
            <Stat label="매수 타이밍" value={guide.buyTiming} multiline />
            <Stat label="홀딩 기준" value={guide.holdTiming} multiline />
            <Stat label="매도 타이밍" value={guide.sellTiming} multiline />
          </div>
        </div>

        {/* 청산 규칙 */}
        {Object.keys(exitRules).length > 0 && (
          <div>
            <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-2">청산 규칙</p>
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 gap-1.5">
              <Stat label="손절 ATR" value={`×${exitRules.stopLossAtrMultiplier ?? exitRules.stop_loss_atr_multiplier ?? "-"}`} />
              {(exitRules.takeProfitPct ?? exitRules.take_profit_pct) ? (
                <Stat label="익절" value={`${((exitRules.takeProfitPct ?? exitRules.take_profit_pct) * 100).toFixed(1)}%`} />
              ) : (
                <Stat label="익절 ATR" value={`×${exitRules.takeProfitAtrMultiplier ?? exitRules.take_profit_atr_multiplier ?? "-"}`} />
              )}
              <Stat label="최대 손절" value={exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct ? `${((exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct) * 100).toFixed(1)}%` : "-"} />
              <Stat label="트레일링" value={(exitRules.trailingStopEnabled ?? exitRules.trailing_stop_enabled) ? "ON" : "OFF"} />
              {(exitRules.maxHoldMinutes ?? exitRules.max_hold_minutes) ? (
                <Stat label="최대 보유" value={`${exitRules.maxHoldMinutes ?? exitRules.max_hold_minutes}분`} />
              ) : (
                <Stat label="트레일링 ATR" value={`×${exitRules.trailingStopAtrMultiplier ?? exitRules.trailing_stop_atr_multiplier ?? "-"}`} />
              )}
            </div>
          </div>
        )}

        {/* 스크리너 설정 */}
        {screener && Object.keys(screener).length > 0 && (
          <div>
            <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-2">스크리너 설정</p>
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-1.5">
              {(screener.pollingIntervalSec ?? screener.polling_interval_sec) != null && (
                <Stat label="폴링 간격" value={`${screener.pollingIntervalSec ?? screener.polling_interval_sec}초`} />
              )}
              {(screener.minVolumeChangePct ?? screener.min_volume_change_pct) != null && (
                <Stat label="최소 거래량 변동" value={`${screener.minVolumeChangePct ?? screener.min_volume_change_pct}%`} />
              )}
              {(screener.minChangePct ?? screener.min_change_pct) != null && (
                <Stat label="최소 등락" value={`${screener.minChangePct ?? screener.min_change_pct}%`} />
              )}
              {(screener.maxChangePct ?? screener.max_change_pct) != null && (
                <Stat label="최대 등락" value={`${screener.maxChangePct ?? screener.max_change_pct}%`} />
              )}
              {(screener.maxPrice ?? screener.max_price) != null && (
                <Stat label="최대 가격" value={`${(((screener.maxPrice ?? screener.max_price) as number) / 10000).toLocaleString()}만원`} />
              )}
              {(screener.maxCandidates ?? screener.max_candidates) != null && (
                <Stat label="최대 후보" value={`${screener.maxCandidates ?? screener.max_candidates}종목`} />
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ── 리스크 관리 카드 ───────────────────────────────────────────
function RiskCard({
  config, onToggle, onEdit, isToggling,
}: {
  config: StrategyConfig;
  onToggle: () => void;
  onEdit: () => void;
  isToggling: boolean;
}) {
  const cfg = config.config as Record<string, any>;

  return (
    <div className="ui-card p-5">
      <div className="flex items-center gap-3">
        {/* 아이콘 */}
        <div className={`w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${
          config.isActive ? "bg-green/10" : "bg-elevated"
        }`}>
          <Shield size={15} className={config.isActive ? "text-green" : "text-tx-3"} />
        </div>

        {/* 이름 */}
        <div className="flex-1 min-w-0">
          <h3 className="font-semibold text-sm">{config.displayName}</h3>
          <p className="text-[11px] text-tx-3 mt-0.5">리스크 관리</p>
        </div>

        {/* 수정 + 토글 */}
        <div className="flex items-center gap-3 shrink-0">
          <button
            onClick={onEdit}
            className="h-7 px-2.5 flex items-center gap-1.5 text-xs text-tx-3 hover:text-tx hover:bg-elevated rounded-lg transition-colors"
          >
            <Pencil size={12} />
            수정
          </button>
          <Toggle checked={config.isActive} onChange={onToggle} disabled={isToggling} />
        </div>
      </div>

      {/* 파라미터 */}
      {Object.keys(cfg).length > 0 && (
        <div className="mt-3 grid grid-cols-2 md:grid-cols-3 gap-1.5">
          {Object.entries(cfg).map(([key, val]) => (
            <Stat key={key} label={key.replace(/_/g, " ")} value={String(val)} />
          ))}
        </div>
      )}
    </div>
  );
}

// ── 공통 스탯 셀 ──────────────────────────────────────────────
function Stat({
  label,
  value,
  multiline = false,
}: {
  label: string;
  value: string | number;
  multiline?: boolean;
}) {
  return (
    <div className="py-1.5 px-2.5 rounded-md bg-bg">
      <p className="text-[10px] text-tx-3 mb-0.5">{label}</p>
      <p className={`text-sm font-medium ${multiline ? "leading-5 whitespace-pre-line break-words" : "num"}`}>
        {value}
      </p>
    </div>
  );
}

// ── JSON 편집 폼 ──────────────────────────────────────────────
function EditForm({ config, onClose }: { config: StrategyConfig; onClose: () => void }) {
  const [json, setJson] = useState(JSON.stringify(config.config, null, 2));
  const [err, setErr] = useState("");
  const initialGuide = getStrategyGuide(config);
  const [summary, setSummary] = useState(initialGuide.summary);
  const [buyTiming, setBuyTiming] = useState(initialGuide.buyTiming);
  const [holdTiming, setHoldTiming] = useState(initialGuide.holdTiming);
  const [sellTiming, setSellTiming] = useState(initialGuide.sellTiming);
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (c: Record<string, unknown>) => strategyApi.update(config.id, { config: c as any }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); onClose(); },
  });
  const isStrategyConfig = config.category === "strategy";
  const save = () => {
    try {
      const parsed = JSON.parse(json) as Record<string, unknown>;
      if (isStrategyConfig) {
        parsed.guide = {
          summary,
          buyTiming,
          holdTiming,
          sellTiming,
        };
      }
      setErr("");
      m.mutate(parsed);
    } catch {
      setErr("유효한 JSON 형식이 아닙니다.");
    }
  };
  return (
    <div className="space-y-4">
      {isStrategyConfig && (
        <div className="grid gap-3">
          <div>
            <p className="text-sm font-medium mb-1">전략 개요</p>
            <textarea className="ui-input min-h-20 resize-y" value={summary} onChange={(e) => setSummary(e.target.value)} />
          </div>
          <div>
            <p className="text-sm font-medium mb-1">매수 타이밍 설명</p>
            <textarea className="ui-input min-h-20 resize-y" value={buyTiming} onChange={(e) => setBuyTiming(e.target.value)} />
          </div>
          <div>
            <p className="text-sm font-medium mb-1">홀딩 기준 설명</p>
            <textarea className="ui-input min-h-20 resize-y" value={holdTiming} onChange={(e) => setHoldTiming(e.target.value)} />
          </div>
          <div>
            <p className="text-sm font-medium mb-1">매도 타이밍 설명</p>
            <textarea className="ui-input min-h-20 resize-y" value={sellTiming} onChange={(e) => setSellTiming(e.target.value)} />
          </div>
        </div>
      )}
      <textarea
        className="ui-input h-96 font-mono text-sm resize-none"
        value={json}
        onChange={(e) => setJson(e.target.value)}
        spellCheck={false}
      />
      {err && <p className="text-sm text-red">{err}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>취소</Button>
        <Button onClick={save} disabled={m.isPending}>{m.isPending ? "저장 중..." : "저장"}</Button>
      </div>
    </div>
  );
}
