import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import { Badge } from "@/shared/ui/Badge";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Button } from "@/shared/ui/Button";
import { Pencil, Check, Zap, TrendingUp, Crosshair, Lock, Info, RotateCcw } from "lucide-react";

const TABS = [
  { key: "strategy", label: "매매 전략" },
  { key: "env", label: "거래 환경" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

// ── 전략 가이드 ──────────────────────────────────────────────────
type StrategyGuide = { summary: string; buyTiming: string; holdTiming: string; sellTiming: string };

function getStrategyGuide(config: StrategyConfig): StrategyGuide {
  const cfg = config.config as Record<string, any>;
  const st = String(cfg.strategyType || cfg.strategy_type || "default");
  const guide = cfg.guide || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};

  let fb: StrategyGuide;
  if (st.includes("swing")) {
    const sl = cfg.stopLossPct ?? cfg.stop_loss_pct ?? -0.05;
    const tp = cfg.takeProfitPct ?? cfg.take_profit_pct ?? 0.10;
    const md = cfg.maxHoldDays ?? cfg.max_hold_days ?? 10;
    fb = {
      summary: "DART 공시를 AI가 분석하여 1~2주 보유 스윙 매매를 수행합니다.",
      buyTiming: `16시에 공시 수집 → AI 30점 만점 점수화 → ${cfg.minAiScore ?? cfg.min_ai_score ?? 18}점 이상 다음 날 09:45에 매수`,
      holdTiming: "매일 14시에 보유 종목의 손절/익절/기간만료 조건 체크",
      sellTiming: `손절 ${(sl * 100).toFixed(0)}% / 익절 +${(tp * 100).toFixed(0)}% / 최대 ${md}거래일`,
    };
  } else if (st.includes("scalp")) {
    const tpPct = exitRules.takeProfitPct ?? exitRules.take_profit_pct;
    const maxMin = exitRules.maxHoldMinutes ?? exitRules.max_hold_minutes;
    fb = {
      summary: "1분봉 기반 단기 스캘핑. 2개 이상 지표 동의 시 진입.",
      buyTiming: "RSI, MACD, VWAP, 거래량 신호가 동시에 강해질 때 매수",
      holdTiming: "손절/익절/트레일링 청산 규칙을 우선 적용",
      sellTiming: `익절 ${tpPct ? `${(tpPct * 100).toFixed(1)}%` : "-"} / 최대 보유 ${maxMin ?? "-"}분`,
    };
  } else {
    fb = { summary: "추세 추종 전략.", buyTiming: "다중 지표 확인 시 진입", holdTiming: "규칙 기반 청산", sellTiming: "손절/익절/장마감 청산" };
  }
  return { summary: guide.summary || fb.summary, buyTiming: guide.buyTiming || fb.buyTiming, holdTiming: guide.holdTiming || fb.holdTiming, sellTiming: guide.sellTiming || fb.sellTiming };
}

function StrategyTypeIcon({ type, active }: { type: string; active: boolean }) {
  const cls = active ? "text-gold" : "text-tx-3";
  if (type.includes("scalp")) return <Zap size={15} className={cls} />;
  if (type.includes("swing")) return <TrendingUp size={15} className={cls} />;
  return <Crosshair size={15} className={cls} />;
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
  const qc = useQueryClient();

  const { data: configs, isLoading } = useQuery({ queryKey: ["strategy-configs"], queryFn: strategyApi.getList });
  const { data: engineParams } = useQuery({ queryKey: ["engine-params"], queryFn: () => strategyApi.getEngineParams().then((r) => r.data) });

  const activateMut = useMutation({ mutationFn: (id: string) => strategyApi.update(id, { isActive: true }), onSuccess: () => qc.invalidateQueries({ queryKey: ["strategy-configs"] }) });
  const resetMut = useMutation({ mutationFn: () => strategyApi.resetDefaults(), onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); qc.invalidateQueries({ queryKey: ["engine-params"] }); } });

  const strategies = configs?.filter((c) => c.category === "strategy") ?? [];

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
              {strategies.length === 0 ? (
                <div className="ui-card"><EmptyState icon="📈" message="전략이 없습니다" /></div>
              ) : strategies.map((cfg) => (
                <StrategyCard key={cfg.id} config={cfg} onActivate={() => activateMut.mutate(cfg.id)} onEdit={() => setEditTarget(cfg)} isActivating={activateMut.isPending} />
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
    </div>
  );
}

// ── 거래 환경 ────────────────────────────────────────────────────
function EnvSection({ engineParams }: { engineParams: any }) {
  const items = [
    { label: "매매 수수료", value: `${((engineParams?.commissionRate ?? 0.00015) * 100).toFixed(3)}%`, desc: "매수·매도 양방향" },
    { label: "매도 세금", value: `${((engineParams?.taxRate ?? 0.0018) * 100).toFixed(2)}%`, desc: "증권거래세 (2026년)" },
    { label: "장 마감 시간", value: engineParams?.marketCloseExitTime ?? "15:20", desc: "이후 신규 진입 차단" },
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
function StrategyCard({ config, onActivate, onEdit, isActivating }: {
  config: StrategyConfig; onActivate: () => void; onEdit: () => void; isActivating: boolean;
}) {
  const cfg = config.config as Record<string, any>;
  const strategyType = cfg.strategyType || cfg.strategy_type || "default";
  const guide = getStrategyGuide(config);
  const params = extractDisplayParams(cfg, strategyType);
  const aiPrompt = cfg.ai_prompt || cfg.aiPrompt || "";
  const risk = cfg.risk || {};

  return (
    <div className={`ui-card overflow-hidden ${config.isActive ? "border-gold/30" : ""}`}>
      {config.isActive && <div className="h-px bg-gradient-to-r from-transparent via-gold to-transparent opacity-60" />}
      <div className="p-5">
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
            <button onClick={onEdit} className="h-7 px-2.5 flex items-center gap-1.5 text-xs text-tx-3 hover:text-tx hover:bg-elevated rounded-lg transition-colors"><Pencil size={12} />수정</button>
            {!config.isActive && (
              <button onClick={onActivate} disabled={isActivating} className="h-7 px-3 flex items-center gap-1.5 text-xs bg-gold/10 text-gold hover:bg-gold/20 rounded-lg transition-colors disabled:opacity-40 font-medium"><Check size={12} />{isActivating ? "변경 중" : "선택"}</button>
            )}
          </div>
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
    const slAtr = exitRules.stopLossAtrMultiplier ?? exitRules.stop_loss_atr_multiplier; if (slAtr != null) params.push({ label: "손절 ATR", value: `×${slAtr}` });
    const etpPct = exitRules.takeProfitPct ?? exitRules.take_profit_pct; if (etpPct != null) params.push({ label: "익절", value: `+${(etpPct * 100).toFixed(1)}%` });
    const maxSl = exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct; if (maxSl != null) params.push({ label: "최대 손절", value: `${(maxSl * 100).toFixed(1)}%` });
    const trail = exitRules.trailingStopEnabled ?? exitRules.trailing_stop_enabled; if (trail != null) params.push({ label: "트레일링", value: trail ? "ON" : "OFF" });
    const maxMin = exitRules.maxHoldMinutes ?? exitRules.max_hold_minutes; if (maxMin != null) params.push({ label: "최대 보유", value: `${maxMin}분` });
    params.push({ label: "평가 쿨다운", value: "30초" });
    params.push({ label: "시초가 대기", value: "30분" });
    params.push({ label: "AI 차단 신뢰도", value: "70%" });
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

// ── 리스크 필드 정의 ─────────────────────────────────────────────
const RISK_FIELDS: { key: string; label: string; type: string; step?: number; unit?: string }[] = [
  { key: "max_position_ratio", label: "종목당 최대 비율", type: "percent", step: 0.01 },
  { key: "daily_max_loss_rate", label: "일일 손실 한도", type: "percent", step: 0.01 },
  { key: "max_consecutive_losses", label: "연속 손실 한도", type: "int", unit: "회" },
  { key: "daily_max_trades", label: "일일 최대 거래", type: "int", unit: "건" },
  { key: "daily_max_order_amount", label: "일일 주문 한도", type: "money" },
  { key: "min_order_interval_sec", label: "동일 종목 간격", type: "int", unit: "초" },
  { key: "max_concurrent_holdings", label: "최대 보유 종목", type: "int", unit: "개" },
];

// ── 편집 폼 ──────────────────────────────────────────────────────
function EditForm({ config, onClose }: { config: StrategyConfig; onClose: () => void }) {
  const cfg = config.config as Record<string, any>;
  const isStrategy = config.category === "strategy";
  const initialGuide = isStrategy ? getStrategyGuide(config) : null;

  const [summary, setSummary] = useState(initialGuide?.summary ?? "");
  const [buyTiming, setBuyTiming] = useState(initialGuide?.buyTiming ?? "");
  const [holdTiming, setHoldTiming] = useState(initialGuide?.holdTiming ?? "");
  const [sellTiming, setSellTiming] = useState(initialGuide?.sellTiming ?? "");
  const [aiPrompt, setAiPrompt] = useState(cfg.ai_prompt || cfg.aiPrompt || "");

  // 리스크 필드를 별도 state로 관리
  const initialRisk = cfg.risk || {};
  const [risk, setRisk] = useState<Record<string, number>>(() => {
    const r: Record<string, number> = {};
    for (const f of RISK_FIELDS) r[f.key] = initialRisk[f.key] ?? 0;
    return r;
  });
  const updateRisk = (key: string, val: number) => setRisk((prev) => ({ ...prev, [key]: val }));

  // JSON에서 guide, ai_prompt, risk 제외
  const jsonObj = { ...cfg };
  delete jsonObj.guide; delete jsonObj.ai_prompt; delete jsonObj.aiPrompt; delete jsonObj.risk;
  const [json, setJson] = useState(JSON.stringify(jsonObj, null, 2));
  const [err, setErr] = useState("");

  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (c: Record<string, unknown>) => strategyApi.update(config.id, { config: c as any }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); onClose(); },
  });

  const save = () => {
    try {
      const parsed = JSON.parse(json) as Record<string, unknown>;
      if (isStrategy) {
        parsed.guide = { summary, buyTiming, holdTiming, sellTiming };
        if (aiPrompt.trim()) parsed.ai_prompt = aiPrompt;
        parsed.risk = risk;
      }
      setErr(""); m.mutate(parsed);
    } catch { setErr("유효한 JSON 형식이 아닙니다."); }
  };

  return (
    <div className="space-y-4">
      {isStrategy && (
        <>
          <div className="grid gap-3">
            <div><p className="text-sm font-medium mb-1">전략 개요</p><textarea className="ui-input min-h-14 resize-y" value={summary} onChange={(e) => setSummary(e.target.value)} /></div>
            <div><p className="text-sm font-medium mb-1">매수 타이밍</p><textarea className="ui-input min-h-14 resize-y" value={buyTiming} onChange={(e) => setBuyTiming(e.target.value)} /></div>
            <div><p className="text-sm font-medium mb-1">홀딩 기준</p><textarea className="ui-input min-h-14 resize-y" value={holdTiming} onChange={(e) => setHoldTiming(e.target.value)} /></div>
            <div><p className="text-sm font-medium mb-1">매도 타이밍</p><textarea className="ui-input min-h-14 resize-y" value={sellTiming} onChange={(e) => setSellTiming(e.target.value)} /></div>
          </div>

          {/* 리스크 관리 폼 */}
          <div>
            <p className="text-sm font-medium mb-2">리스크 관리</p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              {RISK_FIELDS.map((f) => {
                const raw = risk[f.key] ?? 0;
                const displayVal = f.type === "percent" ? (raw * 100).toFixed(1) : f.type === "money" ? (raw / 10000).toString() : String(raw);
                return (
                  <div key={f.key}>
                    <label className="text-xs text-tx-3 mb-1 block">{f.label}</label>
                    <div className="flex items-center gap-2">
                      <input
                        type="number"
                        step={f.step ?? 1}
                        className="ui-input flex-1 text-sm num"
                        value={displayVal}
                        onChange={(e) => {
                          const v = parseFloat(e.target.value) || 0;
                          updateRisk(f.key, f.type === "percent" ? v / 100 : f.type === "money" ? v * 10000 : v);
                        }}
                      />
                      <span className="text-xs text-tx-3 shrink-0 w-10">
                        {f.type === "percent" ? "%" : f.type === "money" ? "만원" : f.unit ?? ""}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div>
            <p className="text-sm font-medium mb-1">AI 시스템 프롬프트</p>
            <p className="text-[11px] text-tx-3 mb-2">비워두면 기본 프롬프트가 사용됩니다.</p>
            <textarea className="ui-input h-48 font-mono text-xs resize-y" value={aiPrompt} onChange={(e) => setAiPrompt(e.target.value)} spellCheck={false} placeholder="비워두면 기본 프롬프트 사용" />
          </div>
        </>
      )}
      <div>
        <p className="text-sm font-medium mb-1">전략 설정 JSON</p>
        <textarea className="ui-input h-64 font-mono text-xs resize-none" value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} />
      </div>
      {err && <p className="text-sm text-red">{err}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>취소</Button>
        <Button onClick={save} disabled={m.isPending}>{m.isPending ? "저장 중..." : "저장"}</Button>
      </div>
    </div>
  );
}
