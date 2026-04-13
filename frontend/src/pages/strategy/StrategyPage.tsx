import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi, type StrategyConfig, type ScanResult } from "@/entities/strategy";
import { Badge } from "@/shared/ui/Badge";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Button } from "@/shared/ui/Button";
import { Pencil, Zap, TrendingUp, Crosshair, Lock, Info, RotateCcw, ScanSearch } from "lucide-react";
import { getStrategyColorValue, getStrategyBorderColor, getStrategyAccentLine, initStrategyLabels } from "@/shared/lib/strategy-label";

const TABS = [
  { key: "strategy", label: "매매 전략" },
  { key: "env", label: "거래 환경" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

// ── 전략 가이드 ──────────────────────────────────────────────────
type StrategyGuide = { summary: string; buyTiming: string; holdTiming: string; sellTiming: string };

function pctText(value: unknown, digits = 1, withPlus = false): string {
  if (value == null || Number.isNaN(Number(value))) return "-";
  const num = Number(value) * 100;
  const abs = Math.abs(num).toFixed(digits);
  if (num > 0 && withPlus) return `+${abs}%`;
  if (num < 0) return `-${abs}%`;
  return `${abs}%`;
}

/** exit_rules에서 새 구조 / flat 키 양쪽 지원하여 값 추출 */
function resolveExit(er: Record<string, any>) {
  const sl = er.stop_loss ?? er.stopLoss ?? {};
  const tp = er.take_profit ?? er.takeProfit ?? {};
  const ptp = er.partial_take_profit ?? er.partialTakeProfit ?? {};
  const mh = er.max_hold ?? er.maxHold ?? {};
  const ts = er.trailing_stop ?? er.trailingStop ?? {};
  const lvl0 = Array.isArray(ptp.levels) && ptp.levels.length > 0 ? ptp.levels[0] : null;
  return {
    tpPct: tp.pct ?? er.takeProfitPct ?? er.take_profit_pct,
    partialTpPct: lvl0?.pct ?? er.partialTakeProfitPct ?? er.partial_take_profit_pct,
    partialTpRatio: lvl0?.sell_ratio ?? lvl0?.sellRatio ?? er.partialTakeProfitRatio ?? er.partial_take_profit_ratio,
    minSlPct: sl.min_pct ?? sl.minPct ?? er.minStopLossPct ?? er.min_stop_loss_pct,
    maxSlPct: sl.max_pct ?? sl.maxPct ?? er.maxStopLossPct ?? er.max_stop_loss_pct,
    slPct: sl.pct ?? er.stopLossPct ?? er.stop_loss_pct,
    slAtrMult: sl.atr_multiplier ?? sl.atrMultiplier ?? er.stopLossAtrMultiplier ?? er.stop_loss_atr_multiplier,
    tpAtrMult: tp.atr_multiplier ?? tp.atrMultiplier ?? er.takeProfitAtrMultiplier ?? er.take_profit_atr_multiplier,
    maxHoldMin: mh.mode === "minutes" ? mh.value : (er.maxHoldMinutes ?? er.max_hold_minutes),
    maxHoldDays: mh.mode === "days" ? mh.value : (er.maxHoldDays ?? er.max_hold_days),
    trailingEnabled: ts.is_enabled ?? ts.isEnabled ?? er.trailingStopEnabled ?? er.trailing_stop_enabled,
    trailingAtrMult: ts.atr_multiplier ?? ts.atrMultiplier ?? er.trailingStopAtrMultiplier ?? er.trailing_stop_atr_multiplier,
  };
}

function getStrategyGuide(config: StrategyConfig): StrategyGuide {
  const cfg = config.config as Record<string, any>;
  const st = String(cfg.strategyType || cfg.strategy_type || "default");
  const guide = cfg.guide || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};
  const ex = resolveExit(exitRules);

  let fb: StrategyGuide;
  if (st.includes("swing")) {
    const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct ?? -0.05;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct ?? 0.10;
    const md = ex.maxHoldDays ?? cfg.maxHoldDays ?? cfg.max_hold_days ?? 10;
    const score = cfg.minAiScore ?? cfg.min_ai_score ?? cfg.minRsiMomentumScore ?? cfg.min_rsi_momentum_score;
    fb = {
      summary: guide.summary || "후보 스캔과 점수 기준을 통과한 종목을 다음 거래일에 진입하는 스윙 전략입니다.",
      buyTiming: score != null
        ? `후보를 스캔한 뒤 기준 점수 ${score} 이상 종목만 다음 거래일에 매수`
        : "후보를 스캔한 뒤 조건을 통과한 종목만 다음 거래일에 매수",
      holdTiming: "매일 보유 종목의 손절, 익절, 기간만료 조건을 점검",
      sellTiming: `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)} / 최대 ${md}거래일`,
    };
  } else if (st.includes("scalp")) {
    const minSig = cfg.minBuySignalCount ?? cfg.min_buy_signal_count ?? cfg.minSignalCount ?? cfg.min_signal_count ?? 2;
    const opposing = cfg.maxOpposingSignals ?? cfg.max_opposing_signals;
    fb = {
      summary: guide.summary || "1분봉 기반 단기 스캘핑. 짧은 구간의 모멘텀과 체결 품질을 기준으로 진입합니다.",
      buyTiming: opposing != null
        ? `매수 신호 ${minSig}개 이상, 반대 신호 ${opposing}개 이하일 때 진입`
        : `매수 신호 ${minSig}개 이상일 때 진입`,
      holdTiming: "분할 익절, 전량 익절, 트레일링, 시간 청산 규칙을 순차 적용",
      sellTiming: `분할 ${pctText(ex.partialTpPct, 1, true)} / 전량 ${pctText(ex.tpPct, 1, true)} / 손절 ${pctText(ex.minSlPct)}~${pctText(ex.maxSlPct)} / 최대 ${ex.maxHoldMin ?? "-"}분`,
    };
  } else {
    const sl = ex.slPct ?? cfg.stopLossPct ?? cfg.stop_loss_pct;
    const tp = ex.tpPct ?? cfg.takeProfitPct ?? cfg.take_profit_pct;
    fb = {
      summary: guide.summary || "조건을 만족한 종목을 추세와 패턴 기준으로 진입하는 전략입니다.",
      buyTiming: "스캐너와 보조 조건을 통과한 종목만 진입",
      holdTiming: "손절, 익절, 시간 만료 규칙을 기준으로 청산",
      sellTiming: `손절 ${pctText(sl)} / 익절 ${pctText(tp, 1, true)}`,
    };
  }
  return fb;
}

type StrategySchedule = { scanTime: string; entryWindow: string; exitTime: string; mode: "realtime" | "scheduled" };

function getStrategySchedule(config: StrategyConfig): StrategySchedule {
  const cfg = config.config as Record<string, any>;
  const st = String(cfg.strategyType || cfg.strategy_type || "default");

  if (st.includes("scalp")) {
    const intervalSec = cfg.screener?.polling_interval_sec ?? cfg.screener?.pollingIntervalSec ?? 60;
    const intervalLabel = intervalSec >= 60 ? `${Math.round(intervalSec / 60)}분` : `${intervalSec}초`;
    return { scanTime: `장중 실시간 (${intervalLabel} 간격)`, entryWindow: "09:30 ~ 15:20", exitTime: "15:20 ~ 15:30 강제청산", mode: "realtime" };
  }
  if (st === "daytrading") {
    const intervalSec = cfg.scan_interval_sec ?? cfg.scanIntervalSec ?? 300;
    const intervalLabel = intervalSec >= 60 ? `${Math.round(intervalSec / 60)}분` : `${intervalSec}초`;
    const tw = cfg.trading_windows ?? cfg.tradingWindows ?? {};
    const orbStart = tw.orb_start ?? tw.orbStart ?? "09:05";
    const orbEnd = tw.orb_end ?? tw.orbEnd ?? "10:30";
    const pbStart = tw.pullback_start ?? tw.pullbackStart ?? "13:00";
    const pbEnd = tw.pullback_end ?? tw.pullbackEnd ?? "14:20";
    const feStart = tw.force_exit_start ?? tw.forceExitStart ?? "15:15";
    const feEnd = tw.force_exit_end ?? tw.forceExitEnd ?? "15:20";
    return {
      scanTime: `장중 실시간 (${intervalLabel} 간격)`,
      entryWindow: `ORB ${orbStart}~${orbEnd} / VWAP ${pbStart}~${pbEnd}`,
      exitTime: `${feStart} ~ ${feEnd} 강제청산`,
      mode: "realtime",
    };
  }
  if (st === "swing") {
    return { scanTime: "16:00 ~ 16:05 (장 마감 후)", entryWindow: "익일 09:45~09:55 / 13:00~13:15", exitTime: "14:00 ~ 14:05", mode: "scheduled" };
  }
  if (st === "swing_rsi_momentum") {
    return { scanTime: "15:40 ~ 15:50", entryWindow: "익일 09:10 ~ 09:20", exitTime: "14:00 ~ 14:10", mode: "scheduled" };
  }
  if (st === "closing_price" || st === "breakout") {
    return { scanTime: "15:10 ~ 15:18", entryWindow: "15:20 ~ 15:30 (동시호가)", exitTime: "익일 09:00 ~ 10:00", mode: "scheduled" };
  }
  if (st === "pullback") {
    return { scanTime: "14:30 ~ 14:40", entryWindow: "15:20 ~ 15:30 (동시호가)", exitTime: "익일 09:00 ~ 10:30", mode: "scheduled" };
  }
  return { scanTime: "-", entryWindow: "-", exitTime: "-", mode: "scheduled" };
}

function StrategyTypeIcon({ type, color, active }: { type: string; color: string; active: boolean }) {
  const style = { color: active ? color : `${color}CC` };
  if (type.includes("scalp")) return <Zap size={15} style={style} />;
  if (type.includes("swing")) return <TrendingUp size={15} style={style} />;
  return <Crosshair size={15} style={style} />;
}

// ── 리스크 라벨 ──────────────────────────────────────────────────
const RISK_LABELS: Record<string, string> = {
  max_position_ratio: "종목당 최대 비율", daily_max_loss_rate: "일일 손실 한도",
  max_consecutive_losses: "연속 손실 한도", daily_max_trades: "일일 최대 거래",
  daily_max_order_amount: "일일 주문 한도", min_order_interval_sec: "동일 종목 간격",
  max_concurrent_holdings: "최대 보유 종목",
};
function formatRiskValue(key: string, val: unknown): string {
  if (key.includes("ratio") || key.includes("rate")) return `${(Number(val) * 100).toFixed(1)}%`;
  if (key.includes("amount")) return `${(Number(val) / 10000).toLocaleString()}만원`;
  if (key.includes("sec")) return `${val}초`;
  if (key.includes("holdings")) return `${val}개`;
  if (key.includes("trades")) return `${val}건`;
  if (key.includes("losses")) return `${val}회`;
  return String(val);
}

// ══════════════════════════════════════════════════════════════════
export function Component() {
  const [tab, setTab] = useState<TabKey>("strategy");
  const [editTarget, setEditTarget] = useState<StrategyConfig | null>(null);
  const [scanResult, setScanResult] = useState<ScanResult | null>(null);
  const qc = useQueryClient();

  const { data: configs, isLoading } = useQuery({ queryKey: ["strategy-configs"], queryFn: strategyApi.getList });
  const { data: engineParams } = useQuery({ queryKey: ["engine-params"], queryFn: () => strategyApi.getEngineParams().then((r) => r.data) });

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
  const resetMut = useMutation({ mutationFn: () => strategyApi.resetDefaults(), onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); qc.invalidateQueries({ queryKey: ["engine-params"] }); } });

  const STRATEGY_ORDER: Record<string, number> = {
    swing: 0,
    swing_rsi_momentum: 1,
    closing_price: 2,
    breakout: 3,
    scalping: 4,
    default: 5,
  };
  const getAllocPct = (cfg: Record<string, any>) =>
    (cfg.capital_allocation_pct ?? cfg.capitalAllocationPct ?? 0) as number;

  const strategies = (configs?.filter((c) => c.category === "strategy") ?? []).sort((a, b) => {
    const ta = String((a.config as any).strategy_type ?? (a.config as any).strategyType ?? "");
    const tb = String((b.config as any).strategy_type ?? (b.config as any).strategyType ?? "");
    return (STRATEGY_ORDER[ta] ?? 99) - (STRATEGY_ORDER[tb] ?? 99);
  });
  const totalAllocation = strategies
    .filter((s) => s.isActive)
    .reduce((sum, s) => sum + getAllocPct(s.config as any), 0);

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">전략 설정</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">매매 전략과 리스크를 한 곳에서 관리</p>
      </div>

      <div className="flex gap-1 bg-bg rounded-lg p-1 animate-in delay-1">
        {TABS.map((t) => (
          <button key={t.key} onClick={() => setTab(t.key)} className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${tab === t.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}>{t.label}</button>
        ))}
      </div>

      {isLoading ? <Spinner size="lg" /> : (
        <>
          {tab === "strategy" && (
            <section className="space-y-3 animate-in">
              {strategies.length > 0 && (
                <div className="flex items-center gap-2 px-1">
                  <span className="text-sm text-tx-2">총 자금 배분:</span>
                  <span className={`text-sm font-bold ${totalAllocation > 1 ? "text-red-500" : "text-green-500"}`}>
                    {(totalAllocation * 100).toFixed(0)}%
                  </span>
                  {totalAllocation > 1 && (
                    <span className="text-xs text-red-500">⚠ 100% 초과</span>
                  )}
                </div>
              )}
              {strategies.length === 0 ? (
                <div className="ui-card"><EmptyState icon="📈" message="전략이 없습니다" /></div>
              ) : strategies.map((cfg) => (
                <StrategyCard
                  key={cfg.id}
                  config={cfg}
                  onToggle={() => toggleMut.mutate({ id: cfg.id, isActive: !cfg.isActive })}
                  onEdit={() => setEditTarget(cfg)}
                  onScanDone={setScanResult}
                  isToggling={toggleMut.isPending}
                />
              ))}
            </section>
          )}


          {tab === "env" && (
            <section className="space-y-4 animate-in">
              <EnvSection engineParams={engineParams} />
              <div className="ui-card">
                <div className="px-4 md:px-5 py-3 border-b border-border"><span className="text-sm font-semibold text-tx-2">초기화</span></div>
                <div className="px-4 md:px-5 py-4 flex flex-col md:flex-row md:items-center md:justify-between gap-3">
                  <div>
                    <p className="text-sm text-tx-2">전략 기본값 복원</p>
                    <p className="text-xs text-tx-3 mt-1">모든 전략 설정(리스크 포함)을 서버 기본값으로 되돌립니다.</p>
                  </div>
                  <Button variant="ghost" size="sm" disabled={resetMut.isPending} onClick={() => { if (window.confirm("모든 설정을 기본값으로 복원하시겠습니까?")) resetMut.mutate(); }}>
                    <RotateCcw size={13} />{resetMut.isPending ? "초기화 중..." : "기본값 복원"}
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

      {scanResult && (
        <Modal title="종목 스캔 결과" onClose={() => setScanResult(null)} size="lg">
          <ScanResultView result={scanResult} />
        </Modal>
      )}
    </div>
  );
}

// ── 거래 환경 ────────────────────────────────────────────────────
function EnvSection({ engineParams }: { engineParams: any }) {
  const mh = engineParams?.marketHours;
  const items = [
    { label: "매매 수수료 🔒", value: `${((engineParams?.commissionRate ?? 0.00015) * 100).toFixed(3)}%`, desc: "매수·매도 양방향 (시스템 고정값)" },
    { label: "매도 세금 🔒", value: `${((engineParams?.taxRate ?? 0.0018) * 100).toFixed(2)}%`, desc: "증권거래세 코스닥 0.15% + 농특세 0.03% (시스템 고정값)" },
    { label: "정규장 🔒", value: mh?.regular ?? "09:00~15:30", desc: "KRX 정규 매매 시간" },
    { label: "진입 시작 🔒", value: mh?.entryStart ?? "09:30", desc: "시초가 변동 회피 후 신규 진입 허용" },
    { label: "강제 청산 🔒", value: mh?.forceExit ?? "15:20~15:30", desc: "스캘핑/데이트레이딩 당일 포지션 청산" },
    ...(mh?.preMarket ? [{ label: "장전 시간외", value: mh.preMarket, desc: "전일 종가 기준 체결 (실전만)" }] : []),
    ...(mh?.afterHoursClose ? [{ label: "장후 시간외", value: mh.afterHoursClose, desc: "당일 종가 기준 체결 (실전만)" }] : []),
    ...(mh?.afterHoursSingle ? [{ label: "시간외 단일가", value: mh.afterHoursSingle, desc: "10분 단위 단일가 매매 (실전만)" }] : []),
  ];
  return (
    <div className="ui-card">
      <div className="px-4 md:px-5 py-3 border-b border-border flex items-center justify-between">
        <span className="text-sm font-semibold text-tx-2">거래 환경</span>
        <span className="flex items-center gap-1 text-[11px] text-tx-3"><Lock size={11} />시장/법정 규정</span>
      </div>
      <div className="divide-y divide-border">
        {items.map((item) => (
          <div key={item.label} className="flex items-center gap-4 px-4 md:px-5 py-3 opacity-80">
            <div className="flex-1"><div className="flex items-center gap-2"><span className="text-sm text-tx-2">{item.label}</span><div className="group relative"><Info size={12} className="text-tx-3 cursor-help" /><div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-1.5 px-2.5 py-1.5 text-[11px] text-tx-2 bg-elevated border border-border rounded-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-10">{item.desc}</div></div></div></div>
            <span className="num text-sm font-medium text-tx-2">{item.value}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── 전략 카드 ────────────────────────────────────────────────────
function StrategyCard({ config, onToggle, onEdit, onScanDone, isToggling }: {
  config: StrategyConfig; onToggle: () => void; onEdit: () => void; onScanDone: (r: ScanResult) => void; isToggling: boolean;
}) {
  const cfg = config.config as Record<string, any>;
  const strategyType = cfg.strategyType || cfg.strategy_type || "default";
  const guide = getStrategyGuide(config);
  const schedule = getStrategySchedule(config);
  const params = extractDisplayParams(cfg, strategyType);
  const aiPrompt = cfg.ai_prompt || cfg.aiPrompt || "";
  const risk = cfg.risk || {};

  const qc = useQueryClient();
  const currentAllocPct = Math.round(((cfg.capital_allocation_pct ?? cfg.capitalAllocationPct ?? 0) as number) * 100);
  const [allocInput, setAllocInput] = useState(String(currentAllocPct));

  const allocMut = useMutation({
    mutationFn: (pct: number) =>
      strategyApi.update(config.id, { config: { ...cfg, capital_allocation_pct: pct } as any }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-configs"] }),
    onError: (error: any) => {
      alert(error?.response?.data?.error?.message || "자금 배분 저장 실패");
      setAllocInput(String(currentAllocPct));
    },
  });

  const saveAlloc = () => {
    const val = Number(allocInput);
    if (isNaN(val) || val < 0 || val > 100) { setAllocInput(String(currentAllocPct)); return; }
    const newPct = val / 100;
    if (Math.abs(newPct - (cfg.capital_allocation_pct ?? cfg.capitalAllocationPct ?? 0)) > 0.0001) {
      allocMut.mutate(newPct);
    }
  };

  const hasScan = ["swing", "swing_rsi_momentum", "closing_price", "breakout", "pullback"].includes(strategyType);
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
  const cardBorderStyle = { borderColor: config.isActive ? `${strategyColorValue}66` : `${strategyColorValue}33` };
  const titleStyle = { color: strategyColorValue };
  const iconBgStyle = { backgroundColor: config.isActive ? `${strategyColorValue}1F` : `${strategyColorValue}12` };
  const activeBadgeStyle = { backgroundColor: `${strategyColorValue}1F`, color: strategyColorValue };
  const inactiveBadgeStyle = { backgroundColor: `${strategyColorValue}12`, color: `${strategyColorValue}CC` };

  return (
    <div className={`ui-card overflow-hidden ${borderColor}`} style={cardBorderStyle}>
      {config.isActive && <div className={`h-px bg-gradient-to-r from-transparent ${accentLine} to-transparent opacity-60`} />}
      <div className="p-5">
        <div className="flex flex-col sm:flex-row sm:items-start gap-3 mb-4">
          <div className="mt-0.5 w-8 h-8 rounded-lg flex items-center justify-center shrink-0" style={iconBgStyle}>
            <StrategyTypeIcon type={strategyType} color={strategyColorValue} active={config.isActive} />
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="font-semibold text-sm" style={titleStyle}>{config.displayName}</h3>
              {config.isActive
                ? <Badge variant="default" className="border border-transparent" style={activeBadgeStyle}>사용 중</Badge>
                : <Badge variant="default" className="border border-transparent" style={inactiveBadgeStyle}>미사용</Badge>}
            </div>
            <p className="text-[10px] text-tx-3 mt-0.5">{guide.summary}</p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 sm:shrink-0">
            {hasScan && (
              <button
                onClick={() => { if (!scanMut.isPending && window.confirm("종목 스캔을 실행하시겠습니까?\n(1~2분 소요될 수 있습니다)")) scanMut.mutate(); }}
                disabled={scanMut.isPending}
                className="h-7 px-2.5 flex items-center gap-1.5 text-xs text-tx-3 hover:text-gold hover:bg-gold/10 rounded-lg transition-colors disabled:opacity-50"
              >
                <ScanSearch size={12} className={scanMut.isPending ? "animate-spin" : ""} />
                {scanMut.isPending ? "스캔 중..." : "스캔"}
              </button>
            )}
            <button onClick={onEdit} className="h-7 px-2.5 flex items-center gap-1.5 text-xs text-tx-3 hover:text-tx hover:bg-elevated rounded-lg transition-colors"><Pencil size={12} />수정</button>
            <label className={`flex items-center gap-1.5 cursor-pointer select-none ${isToggling ? "opacity-50 pointer-events-none" : ""}`}>
              <div
                onClick={onToggle}
                className={`relative w-9 h-5 rounded-full transition-colors ${config.isActive ? "" : "bg-border"}`}
                style={config.isActive ? { backgroundColor: strategyColorValue } : undefined}
              >
                <span className={`absolute top-0.5 left-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform ${config.isActive ? "translate-x-4" : "translate-x-0"}`} />
              </div>
              <span className="text-xs" style={{ color: config.isActive ? strategyColorValue : `${strategyColorValue}B3` }}>
                {config.isActive ? "활성" : "비활성"}
              </span>
            </label>
          </div>
        </div>

        {/* 자금 배분 인라인 편집 */}
        <div className="flex flex-wrap items-center gap-2 mb-3 px-0.5">
          <span className="text-xs text-tx-3">자금 배분</span>
          <div className="flex items-center gap-1">
            <input
              type="number"
              min={0}
              max={100}
              step={1}
              value={allocInput}
              onChange={(e) => setAllocInput(e.target.value)}
              onBlur={saveAlloc}
              onKeyDown={(e) => { if (e.key === "Enter") { e.currentTarget.blur(); } }}
              disabled={allocMut.isPending}
              className="w-16 h-7 px-2 text-xs text-right num bg-bg border border-border rounded-md focus:outline-none focus:border-gold transition-colors disabled:opacity-50"
            />
            <span className="text-xs text-tx-3">%</span>
          </div>
          {allocMut.isPending && <span className="text-[10px] text-tx-3">저장 중...</span>}
        </div>

        {params.length > 0 && (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 gap-1.5 mb-4">
            {params.map((p) => <Stat key={p.label} label={p.label} value={p.value} />)}
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5 mb-4">
          <Stat label="매수 타이밍" value={guide.buyTiming} multiline />
          <Stat label="홀딩 기준" value={guide.holdTiming} multiline />
          <Stat label="매도 타이밍" value={guide.sellTiming} multiline />
        </div>

        {/* 실행 시간 */}
        <div className="pt-3 border-t border-border mb-4">
          <div className="flex items-center gap-2 mb-2">
            <p className="text-[10px] text-tx-3 uppercase tracking-wider">실행 시간</p>
            <span className={`text-[10px] px-1.5 py-0.5 rounded ${schedule.mode === "realtime" ? "bg-green-500/10 text-green-400" : "bg-blue-500/10 text-blue-400"}`}>
              {schedule.mode === "realtime" ? "장중 실시간" : "시간 예약"}
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-1.5">
            <Stat label="스캔 시간" value={schedule.scanTime} multiline />
            <Stat label="진입 윈도우" value={schedule.entryWindow} multiline />
            <Stat label="청산 시간" value={schedule.exitTime} multiline />
          </div>
        </div>

        {/* 포지션 사이징 */}
        {cfg.position_sizing && (
          <div className="pt-3 border-t border-border">
            <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-2">포지션 사이징</p>
            <div className="grid grid-cols-3 gap-1.5">
              <Stat label="최소 비율" value={`${((cfg.position_sizing.min_ratio ?? 0) * 100).toFixed(0)}%`} />
              <Stat label="기본 비율" value={`${((cfg.position_sizing.base_ratio ?? 0) * 100).toFixed(0)}%`} />
              <Stat label="최대 비율" value={`${((cfg.position_sizing.max_ratio ?? 0) * 100).toFixed(0)}%`} />
            </div>
            {(cfg.position_sizing.tier_max_threshold != null || cfg.position_sizing.tier_base_threshold != null) && (
              <div className="grid grid-cols-2 gap-1.5 mt-1.5">
                {cfg.position_sizing.tier_max_threshold != null && (
                  <Stat label="Max Tier 기준점" value={String(cfg.position_sizing.tier_max_threshold)} />
                )}
                {cfg.position_sizing.tier_base_threshold != null && (
                  <Stat label="Base Tier 기준점" value={String(cfg.position_sizing.tier_base_threshold)} />
                )}
              </div>
            )}
          </div>
        )}

        {/* 리스크 관리 */}
        {Object.keys(risk).length > 0 && (
          <div className="pt-3 border-t border-border">
            <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-2">리스크 관리</p>
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-1.5">
              {Object.entries(risk).map(([key, val]) => <Stat key={key} label={RISK_LABELS[key] ?? key} value={formatRiskValue(key, val)} />)}
            </div>
          </div>
        )}

        {aiPrompt && (
          <div className="pt-3 mt-3 border-t border-border">
            <p className="text-[10px] text-tx-3 uppercase tracking-wider mb-2">AI 시스템 프롬프트</p>
            <pre className="text-[11px] text-tx-2 leading-relaxed bg-bg rounded-lg p-3 max-h-40 overflow-y-auto whitespace-pre-wrap">{aiPrompt}</pre>
          </div>
        )}
      </div>
    </div>
  );
}

// ── 파라미터 추출 ────────────────────────────────────────────────
function extractDisplayParams(cfg: Record<string, any>, strategyType: string): { label: string; value: string }[] {
  const params: { label: string; value: string }[] = [];
  const get = (k1: string, k2: string) => cfg[k1] ?? cfg[k2];
  params.push({ label: "전략 타입", value: strategyType });

  if (strategyType.includes("swing")) {
    const sl = get("stopLossPct", "stop_loss_pct"); if (sl != null) params.push({ label: "손절", value: `${(sl * 100).toFixed(1)}%` });
    const tp = get("takeProfitPct", "take_profit_pct"); if (tp != null) params.push({ label: "익절", value: `+${(tp * 100).toFixed(1)}%` });
    const ptp = get("partialTakeProfitPct", "partial_take_profit_pct"); if (ptp != null) params.push({ label: "분할 익절", value: `+${(ptp * 100).toFixed(1)}%` });
    const ptr = get("partialTakeProfitRatio", "partial_take_profit_ratio"); if (ptr != null) params.push({ label: "분할 비율", value: `${(ptr * 100).toFixed(0)}%` });
    const md = get("maxHoldDays", "max_hold_days"); if (md != null) params.push({ label: "최대 보유", value: `${md}거래일` });
    const nrd = get("noReactionDays", "no_reaction_days"); if (nrd != null) params.push({ label: "무반응 정리", value: `${nrd}거래일` });
    const mh = get("maxHoldings", "max_holdings"); if (mh != null) params.push({ label: "최대 보유종목", value: `${mh}개` });
    const ms = get("minAiScore", "min_ai_score"); if (ms != null) params.push({ label: "최소 AI점수", value: `${ms}/30` });
    const gl = get("gapLimitPct", "gap_limit_pct"); if (gl != null) params.push({ label: "갭 한도", value: `${(gl * 100).toFixed(0)}%` });
    const pr = get("positionRatio", "position_ratio"); if (pr != null) params.push({ label: "투자 비율", value: `${(pr * 100).toFixed(0)}%` });
  } else {
    const minSig = get("minSignalCount", "min_signal_count"); if (minSig != null) params.push({ label: "최소 신호", value: `${minSig}개` });
    const minData = get("minDataLength", "min_data_length"); if (minData != null) params.push({ label: "최소 데이터", value: `${minData}개` });
    const indicators = cfg.indicators || {};
    if (Object.keys(indicators).length > 0) params.push({ label: "지표", value: Object.keys(indicators).join(", ") });
    const exitRules = cfg.exitRules || cfg.exit_rules || {};
    const ex = resolveExit(exitRules);
    if (ex.slAtrMult != null) params.push({ label: "손절 ATR", value: `×${ex.slAtrMult}` });
    if (ex.tpPct != null) params.push({ label: "익절", value: `+${(ex.tpPct * 100).toFixed(1)}%` });
    if (ex.partialTpPct != null) params.push({ label: "분할 익절", value: `+${(ex.partialTpPct * 100).toFixed(1)}%` });
    if (ex.partialTpRatio != null) params.push({ label: "분할 비율", value: `${(ex.partialTpRatio * 100).toFixed(0)}%` });
    if (ex.maxSlPct != null) params.push({ label: "손절", value: `${(ex.maxSlPct * 100).toFixed(1)}%` });
    if (ex.trailingEnabled != null) params.push({ label: "트레일링", value: ex.trailingEnabled ? "ON" : "OFF" });
    if (ex.trailingAtrMult != null) params.push({ label: "트레일링 ATR", value: `×${ex.trailingAtrMult}` });
    if (ex.maxHoldMin != null) params.push({ label: "최대 보유", value: `${ex.maxHoldMin}분` });
    params.push({ label: "평가 쿨다운 🔒", value: "30초" });
    params.push({ label: "시초가 대기 🔒", value: "30분" });
    params.push({ label: "AI 차단 신뢰도 🔒", value: "70%" });
  }
  return params;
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

// ── 편집 폼 (공통 설정 + 고급 JSON) ─────────────────────────────
type EditTab = "common" | "exit" | "json";

function pctToNum(val: unknown): string {
  if (val == null) return "";
  return String(Math.round(Number(val) * 10000) / 100);
}

const COMMON_FIELDS: { key: string; label: string; type: "pct" | "negpct" | "int"; desc: string; min?: number; max?: number; step?: number }[] = [
  { key: "capital_allocation_pct", label: "자금 배분", type: "pct", desc: "전체 자금 중 이 전략에 할당할 비율", min: 0, max: 100, step: 1 },
  { key: "position_ratio", label: "종목당 투자 비율", type: "pct", desc: "배분 자금 내 1종목당 최대 투자 비율", min: 0, max: 100, step: 1 },
  { key: "max_holdings", label: "최대 보유 종목", type: "int", desc: "동시에 보유할 수 있는 최대 종목 수", min: 1, max: 30, step: 1 },
  { key: "stop_loss_pct", label: "손절 기준", type: "negpct", desc: "매수가 대비 손절 매도 기준 (음수)", min: -30, max: 0, step: 0.5 },
  { key: "take_profit_pct", label: "익절 기준", type: "pct", desc: "매수가 대비 전량 익절 기준", min: 0, max: 50, step: 0.5 },
];

const RISK_FIELDS: { key: string; label: string; type: "pct" | "negpct" | "int"; desc: string; min?: number; max?: number; step?: number }[] = [
  { key: "max_position_ratio", label: "종목당 최대 비율", type: "pct", desc: "포트폴리오 내 단일 종목 최대 비중", min: 0, max: 100, step: 1 },
  { key: "daily_max_loss_rate", label: "일일 손실 한도", type: "negpct", desc: "일일 최대 허용 손실률 (음수)", min: -100, max: 0, step: 1 },
  { key: "max_consecutive_losses", label: "연속 손실 한도", type: "int", desc: "연속 손실 허용 횟수 (초과 시 거래 중지)", min: 1, max: 999, step: 1 },
  { key: "daily_max_trades", label: "일일 최대 거래", type: "int", desc: "하루 최대 매매 횟수", min: 1, max: 999, step: 1 },
  { key: "max_concurrent_holdings", label: "최대 동시 보유", type: "int", desc: "동시에 보유할 수 있는 최대 포지션 수", min: 1, max: 30, step: 1 },
];

function EditForm({ config, onClose }: { config: StrategyConfig; onClose: () => void }) {
  const [editTab, setEditTab] = useState<EditTab>("common");
  const [cfg, setCfg] = useState<Record<string, any>>(() => JSON.parse(JSON.stringify(config.config)));
  const [json, setJson] = useState(() => JSON.stringify(config.config, null, 2));
  const [err, setErr] = useState("");

  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (c: Record<string, unknown>) => strategyApi.update(config.id, { config: c as any }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); onClose(); },
  });

  // 탭 전환 시 동기화
  const switchTab = (next: EditTab) => {
    if (editTab === "json" && next === "common") {
      try { setCfg(JSON.parse(json)); setErr(""); } catch { setErr("유효한 JSON 형식이 아닙니다."); return; }
    } else if (editTab === "common" && next === "json") {
      setJson(JSON.stringify(cfg, null, 2));
    }
    setEditTab(next);
  };

  const updateField = (key: string, val: unknown) => {
    setCfg((prev) => ({ ...prev, [key]: val }));
  };

  const updateRiskField = (key: string, val: unknown) => {
    setCfg((prev) => ({ ...prev, risk: { ...(prev.risk || {}), [key]: val } }));
  };

  const save = () => {
    try {
      const data = editTab === "json" ? JSON.parse(json) : cfg;
      setErr(""); m.mutate(data);
    } catch { setErr("유효한 JSON 형식이 아닙니다."); }
  };

  const hasField = (key: string) => key in cfg;
  const hasRisk = cfg.risk && typeof cfg.risk === "object";

  return (
    <div className="space-y-4">
      {/* 탭 헤더 */}
      <div className="flex gap-1 bg-bg rounded-lg p-1">
        <button onClick={() => switchTab("common")} className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${editTab === "common" ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}>공통 설정</button>
        {cfg.exit_rules && <button onClick={() => switchTab("exit")} className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${editTab === "exit" ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}>매도 규칙</button>}
        <button onClick={() => switchTab("json")} className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${editTab === "json" ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}>고급 설정 (JSON)</button>
      </div>

      {editTab === "common" ? (
        <div className="space-y-5 max-h-[60vh] overflow-y-auto pr-1">
          {/* 기본 파라미터 */}
          <div>
            <p className="text-xs font-semibold text-tx-2 mb-3">기본 파라미터</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {COMMON_FIELDS.filter((f) => hasField(f.key)).map((f) => (
                <FieldInput key={f.key} field={f} value={cfg[f.key]} onChange={(v) => updateField(f.key, v)} />
              ))}
            </div>
          </div>

          {/* 포지션 사이징 */}
          {cfg.position_sizing && (
            <div className="pt-4 border-t border-border">
              <p className="text-xs font-semibold text-tx-2 mb-3">포지션 사이징 (종목당 투자 비율)</p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                {[
                  { key: "min_ratio", label: "최소 비율", desc: "약한 신호일 때" },
                  { key: "base_ratio", label: "기본 비율", desc: "보통 신호일 때" },
                  { key: "max_ratio", label: "최대 비율", desc: "강한 신호일 때" },
                ].map((f) => (
                  <div key={f.key}>
                    <label className="block text-[11px] text-tx-3 mb-1">{f.label} <span className="text-tx-4">({f.desc})</span></label>
                    <div className="flex items-center gap-1">
                      <input
                        type="number"
                        step="0.01"
                        min="0.01"
                        max="1.0"
                        className="ui-input text-xs flex-1"
                        value={cfg.position_sizing[f.key] ?? 0}
                        onChange={(e) => setCfg((prev) => ({
                          ...prev,
                          position_sizing: { ...(prev.position_sizing || {}), [f.key]: parseFloat(e.target.value) || 0 },
                        }))}
                      />
                      <span className="text-[11px] text-tx-3 w-10 text-right">{((cfg.position_sizing[f.key] ?? 0) * 100).toFixed(0)}%</span>
                    </div>
                  </div>
                ))}
              </div>
              {[
                { key: "tier_max_threshold", label: "Max Tier 기준점", desc: "이 점수 이상이면 최대 비율" },
                { key: "tier_base_threshold", label: "Base Tier 기준점", desc: "이 점수 이상이면 기본 비율" },
              ].filter((f) => cfg.position_sizing?.[f.key] != null).map((f) => (
                <div key={f.key} className="mt-3">
                  <label className="block text-[11px] text-tx-3 mb-1">{f.label} <span className="text-tx-4">({f.desc})</span></label>
                  <input
                    type="number"
                    step="1"
                    min="0"
                    max="100"
                    className="ui-input text-xs w-full"
                    value={cfg.position_sizing[f.key] ?? 0}
                    onChange={(e) => setCfg((prev) => ({
                      ...prev,
                      position_sizing: { ...(prev.position_sizing || {}), [f.key]: parseInt(e.target.value) || 0 },
                    }))}
                  />
                </div>
              ))}
            </div>
          )}

          {/* 리스크 관리 */}
          {hasRisk && (
            <div className="pt-4 border-t border-border">
              <p className="text-xs font-semibold text-tx-2 mb-3">리스크 관리</p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {RISK_FIELDS.filter((f) => f.key in (cfg.risk || {})).map((f) => (
                  <FieldInput key={f.key} field={f} value={cfg.risk[f.key]} onChange={(v) => updateRiskField(f.key, v)} />
                ))}
              </div>
            </div>
          )}
        </div>
      ) : editTab === "exit" ? (
        <ExitRulesEditor exitRules={cfg.exit_rules || {}} onChange={(er) => setCfg((prev) => ({ ...prev, exit_rules: er }))} />
      ) : (
        <div>
          <p className="text-xs text-tx-3 mb-2">전략 파라미터, 리스크 관리, AI 프롬프트, 가이드 등 모든 설정을 JSON으로 편집합니다.</p>
          <textarea
            className="ui-input h-[500px] font-mono text-xs resize-y"
            value={json}
            onChange={(e) => setJson(e.target.value)}
            spellCheck={false}
          />
        </div>
      )}

      {err && <p className="text-sm text-red">{err}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>취소</Button>
        <Button onClick={save} disabled={m.isPending}>{m.isPending ? "저장 중..." : "저장"}</Button>
      </div>
    </div>
  );
}

// ── 매도 규칙 에디터 ──────────────────────────────────────────
type ExitRule = Record<string, any>;

const EXIT_RULE_SECTIONS: {
  key: string;
  label: string;
  desc: string;
  fields: { key: string; label: string; type: "pct" | "negpct" | "int" | "bool" | "select"; options?: string[]; min?: number; max?: number; step?: number }[];
}[] = [
  {
    key: "stop_loss", label: "손절", desc: "매수가 대비 손절 매도 기준",
    fields: [
      { key: "mode", label: "모드", type: "select", options: ["fixed", "atr"] },
      { key: "pct", label: "손절 비율", type: "negpct", min: -30, max: 0, step: 0.5 },
      { key: "atr_multiplier", label: "ATR 배수", type: "int", min: 0.1, max: 10, step: 0.1 },
      { key: "min_pct", label: "ATR 최소 손절", type: "negpct", min: -30, max: 0, step: 0.5 },
      { key: "max_pct", label: "ATR 최대 손절", type: "negpct", min: -30, max: 0, step: 0.5 },
    ],
  },
  {
    key: "take_profit", label: "익절", desc: "매수가 대비 전량 익절 기준",
    fields: [
      { key: "mode", label: "모드", type: "select", options: ["fixed", "atr"] },
      { key: "pct", label: "익절 비율", type: "pct", min: 0, max: 50, step: 0.5 },
      { key: "atr_multiplier", label: "ATR 배수", type: "int", min: 0.1, max: 10, step: 0.1 },
    ],
  },
  {
    key: "partial_take_profit", label: "분할 익절", desc: "단계별 목표가에서 일부 매도",
    fields: [],
  },
  {
    key: "trailing_stop", label: "트레일링 스탑", desc: "고점 대비 하락 시 매도",
    fields: [
      { key: "atr_multiplier", label: "ATR 배수", type: "int", min: 0.1, max: 10, step: 0.1 },
      { key: "is_activate_after_partial", label: "분할 익절 후 활성화", type: "bool" },
    ],
  },
  {
    key: "max_hold", label: "최대 보유", desc: "기간 초과 시 강제 청산",
    fields: [
      { key: "mode", label: "단위", type: "select", options: ["days", "minutes"] },
      { key: "value", label: "보유 기간", type: "int", min: 1, max: 365, step: 1 },
    ],
  },
  {
    key: "no_reaction", label: "무반응 청산", desc: "일정 기간 수익 미달 시 청산",
    fields: [
      { key: "days", label: "판정 일수", type: "int", min: 1, max: 30, step: 1 },
      { key: "min_profit_pct", label: "최소 수익률", type: "pct", min: 0, max: 10, step: 0.1 },
    ],
  },
  {
    key: "fast_fail", label: "빠른 실패", desc: "진입 후 단기간 내 모멘텀 실패 시 청산",
    fields: [
      { key: "minutes", label: "판정 시간(분)", type: "int", min: 1, max: 30, step: 1 },
      { key: "threshold_pct", label: "기준 수익률", type: "pct", min: -5, max: 5, step: 0.1 },
    ],
  },
  {
    key: "force_exit", label: "시간 강제 청산", desc: "지정 시각에 잔여 포지션 전량 청산",
    fields: [
      { key: "hour", label: "시", type: "int", min: 0, max: 23, step: 1 },
      { key: "minute", label: "분", type: "int", min: 0, max: 59, step: 1 },
    ],
  },
];

function ExitRulesEditor({ exitRules, onChange }: { exitRules: ExitRule; onChange: (er: ExitRule) => void }) {
  const update = (section: string, field: string, val: unknown) => {
    const next = { ...exitRules, [section]: { ...exitRules[section], [field]: val } };
    onChange(next);
  };
  const toggleSection = (section: string) => {
    const cur = exitRules[section] || {};
    const next = { ...exitRules, [section]: { ...cur, is_enabled: !cur.is_enabled } };
    // 손절 비활성화 경고
    if (section === "stop_loss" && cur.is_enabled) {
      if (!confirm("손절을 비활성화하면 무제한 손실이 발생할 수 있습니다. 계속하시겠습니까?")) return;
    }
    onChange(next);
  };

  return (
    <div className="space-y-3 max-h-[60vh] overflow-y-auto pr-1">
      {EXIT_RULE_SECTIONS.map((sec) => {
        const data = exitRules[sec.key];
        if (!data) return null;
        const isEnabled = data.is_enabled ?? false;

        return (
          <div key={sec.key} className={`rounded-lg border transition-colors ${isEnabled ? "border-border bg-card" : "border-border/50 bg-bg/50 opacity-60"}`}>
            <div className="flex items-center justify-between px-3 py-2.5">
              <div className="flex-1">
                <p className="text-xs font-semibold text-tx">{sec.label}</p>
                <p className="text-[10px] text-tx-3">{sec.desc}</p>
              </div>
              <button
                onClick={() => toggleSection(sec.key)}
                className={`relative w-9 h-5 rounded-full transition-colors ${isEnabled ? "bg-green" : "bg-border"}`}
              >
                <span className={`block w-3.5 h-3.5 rounded-full bg-white absolute top-[3px] transition-transform ${isEnabled ? "translate-x-[18px]" : "translate-x-[3px]"}`} />
              </button>
            </div>

            {isEnabled && (
              <div className="px-3 pb-3 space-y-2 border-t border-border/50 pt-2">
                {/* 분할 익절 전용: levels 편집 */}
                {sec.key === "partial_take_profit" && (
                  <PartialLevelsEditor
                    levels={data.levels || []}
                    onChange={(levels) => update(sec.key, "levels", levels)}
                  />
                )}

                {/* 일반 필드 */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {sec.fields.map((f) => {
                    if (f.type === "bool") {
                      return (
                        <label key={f.key} className="flex items-center gap-2 py-2 px-3 rounded-lg bg-bg text-xs">
                          <input type="checkbox" checked={!!data[f.key]} onChange={(e) => update(sec.key, f.key, e.target.checked)} className="rounded accent-gold" />
                          {f.label}
                        </label>
                      );
                    }
                    if (f.type === "select") {
                      return (
                        <div key={f.key} className="py-2 px-3 rounded-lg bg-bg">
                          <label className="text-[10px] text-tx-3 mb-1 block">{f.label}</label>
                          <select
                            value={data[f.key] || f.options?.[0]}
                            onChange={(e) => update(sec.key, f.key, e.target.value)}
                            className="w-full h-7 px-2 text-xs bg-card border border-border rounded-md"
                          >
                            {f.options?.map((o) => <option key={o} value={o}>{o}</option>)}
                          </select>
                        </div>
                      );
                    }
                    return (
                      <FieldInput
                        key={f.key}
                        field={{ key: f.key, label: f.label, type: f.type as "pct" | "negpct" | "int", desc: "", min: f.min, max: f.max, step: f.step }}
                        value={data[f.key]}
                        onChange={(v) => update(sec.key, f.key, v)}
                      />
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function PartialLevelsEditor({ levels, onChange }: { levels: { pct: number; sell_ratio: number }[]; onChange: (l: { pct: number; sell_ratio: number }[]) => void }) {
  const addLevel = () => onChange([...levels, { pct: 0.05, sell_ratio: 0.5 }]);
  const removeLevel = (i: number) => onChange(levels.filter((_, idx) => idx !== i));
  const updateLevel = (i: number, key: "pct" | "sell_ratio", val: number) => {
    const next = levels.map((l, idx) => (idx === i ? { ...l, [key]: val } : l));
    onChange(next);
  };

  return (
    <div className="space-y-2">
      {levels.map((lv, i) => (
        <div key={i} className="flex items-center gap-2 bg-bg rounded-lg px-3 py-2">
          <span className="text-[10px] text-tx-3 w-14">{i + 1}단계</span>
          <div className="flex-1">
            <label className="text-[10px] text-tx-3">목표</label>
            <input
              type="number" step="0.1" min="0" max="50"
              value={Math.round(lv.pct * 10000) / 100}
              onChange={(e) => updateLevel(i, "pct", Number(e.target.value) / 100)}
              className="w-full h-6 px-2 text-xs num bg-card border border-border rounded"
            />
          </div>
          <span className="text-[10px] text-tx-3">%</span>
          <div className="flex-1">
            <label className="text-[10px] text-tx-3">매도비율</label>
            <input
              type="number" step="0.01" min="0" max="1"
              value={lv.sell_ratio}
              onChange={(e) => updateLevel(i, "sell_ratio", Number(e.target.value))}
              className="w-full h-6 px-2 text-xs num bg-card border border-border rounded"
            />
          </div>
          <button onClick={() => removeLevel(i)} className="text-red text-xs hover:text-red/80 ml-1" title="삭제">&times;</button>
        </div>
      ))}
      <button onClick={addLevel} className="text-xs text-gold hover:text-gold/80">+ 단계 추가</button>
    </div>
  );
}

// ── 필드 입력 컴포넌트 ──────────────────────────────────────────
function FieldInput({ field, value, onChange }: {
  field: { key: string; label: string; type: "pct" | "negpct" | "int"; desc: string; min?: number; max?: number; step?: number };
  value: unknown;
  onChange: (v: number) => void;
}) {
  const isPct = field.type === "pct" || field.type === "negpct";
  const displayVal = isPct ? pctToNum(value) : String(value ?? "");

  const handleChange = (raw: string) => {
    const n = Number(raw);
    if (raw === "" || isNaN(n)) return;
    onChange(isPct ? n / 100 : n);
  };

  const displayMin = field.min ?? (field.type === "negpct" ? -100 : 0);
  const displayMax = field.max ?? 100;
  const displayStep = field.step ?? (isPct ? 0.5 : 1);

  return (
    <div className="py-2.5 px-3 rounded-lg bg-bg">
      <div className="flex items-center justify-between mb-1.5">
        <label className="text-xs font-medium text-tx-2">{field.label}</label>
        <div className="flex items-center gap-1">
          <input
            type="number"
            min={displayMin}
            max={displayMax}
            step={displayStep}
            value={displayVal}
            onChange={(e) => handleChange(e.target.value)}
            className="w-20 h-7 px-2 text-xs text-right num bg-card border border-border rounded-md focus:outline-none focus:border-gold transition-colors"
          />
          {isPct && <span className="text-xs text-tx-3">%</span>}
          {field.type === "int" && field.key.includes("holdings") && <span className="text-xs text-tx-3">개</span>}
          {field.type === "int" && field.key.includes("losses") && <span className="text-xs text-tx-3">회</span>}
          {field.type === "int" && field.key.includes("trades") && <span className="text-xs text-tx-3">건</span>}
        </div>
      </div>
      <input
        type="range"
        min={displayMin}
        max={displayMax}
        step={displayStep}
        value={Number(displayVal) || 0}
        onChange={(e) => handleChange(e.target.value)}
        className="w-full h-1.5 bg-border rounded-full appearance-none cursor-pointer accent-gold"
      />
      <p className="text-[10px] text-tx-3 mt-1">{field.desc}</p>
    </div>
  );
}

// ── 스캔 결과 (통합) ────────────────────────────────────────────
function ScanResultView({ result }: { result: ScanResult }) {
  const TAG_COLORS: Record<string, string> = {
    "매수후보": "info", "신규 크로스": "info", "earnings": "info", "contract": "info",
    "positive": "info", "미달": "default", "기등록": "default", "AI차단": "default",
  };
  const actionable = result.candidates.filter((c) => c.isActionable);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-4">
        <div className="py-1.5 px-3 rounded-md bg-bg">
          <p className="text-[10px] text-tx-3">매수 후보</p>
          <p className="text-lg font-bold num">{result.count}건</p>
        </div>
        <div className="py-1.5 px-3 rounded-md bg-bg">
          <p className="text-[10px] text-tx-3">전체 스캔</p>
          <p className="text-lg font-bold num">{result.candidates.length}건</p>
        </div>
      </div>

      {result.candidates.length === 0 ? (
        <p className="text-sm text-tx-3 py-8 text-center">조건에 맞는 종목이 없습니다.</p>
      ) : (
        <div className="max-h-[400px] overflow-y-auto space-y-2">
          {result.candidates.map((c) => (
            <div key={c.stockCode} className={`px-4 py-3 rounded-lg bg-bg ${c.isActionable ? "" : "opacity-50"}`}>
              <div className="flex items-center justify-between mb-1">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold">{c.corpName}</span>
                  <span className="text-xs text-tx-3 num">{c.stockCode}</span>
                  {c.tags.map((t) => <Badge key={t} variant={(TAG_COLORS[t] ?? "default") as any}>{t}</Badge>)}
                </div>
                <span className="text-sm font-bold num">{c.score}점</span>
              </div>
              <p className="text-xs text-tx-2 mb-0.5">{c.headline}</p>
              {c.detail && <p className="text-[11px] text-tx-3 line-clamp-2">{c.detail}</p>}
            </div>
          ))}
        </div>
      )}

      {actionable.length > 0 && (
        <p className="text-xs text-tx-3">
          {actionable.length}건이 공시 분석 목록에 저장되었습니다. 다음 거래일에 자동 매수됩니다.
        </p>
      )}
    </div>
  );
}
