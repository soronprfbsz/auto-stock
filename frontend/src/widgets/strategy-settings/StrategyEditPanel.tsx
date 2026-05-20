import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Lock } from "lucide-react";

import {
  strategyApi,
  type StrategyConfig,
  type EditTab,
  COMMON_FIELDS,
  RISK_FIELDS,
  LOCKED_FIELDS,
  POSITION_SIZING_FIELDS,
  POSITION_THRESHOLD_FIELDS,
  SCAN_SECTION_LABELS,
  CUSTOM_SECTION_LABELS,
  EDIT_TABS,
} from "@/entities/strategy";
import { Button } from "@/shared/ui/Button";

const CONFIG_LABELS: Record<string, string> = {
  volume_ratio_max: "거래량비율 상한", high_change_min: "최소 등락률", ma_period: "이동평균 기간",
  min_trading_value: "최소 거래대금", bb_period: "볼린저밴드 기간", bb_num_std: "볼린저밴드 표준편차",
  max_candidates: "최대 후보 수", volume_ratio_min: "거래량비율 하한",
  min_change_rate: "최소 등락률", max_change_rate: "최대 등락률",
  close_vs_high_min: "종가/고가 비율(min)", close_vs_high_exclude: "종가/고가 제외",
  high_lookback: "고가 조회 기간", pullback_min: "눌림 최소", pullback_max: "눌림 최대",
  ma_short: "단기 이평", ma_long: "장기 이평", max_bearish_candles: "최대 음봉 수", min_score: "최소 점수",
  polling_interval_sec: "폴링 간격(초)", min_volume_change_rate: "최소 거래량변화율",
  max_price: "최대 가격", max_spread_pct: "최대 스프레드",
  momentum_exception_min_change_rate: "모멘텀예외 최소등락",
  momentum_exception_max_change_rate: "모멘텀예외 최대등락",
  momentum_exception_min_volume_change_rate: "모멘텀예외 최소거래량",
  momentum_exception_min_trading_value: "모멘텀예외 최소거래대금",
  momentum_exception_max_spread_pct: "모멘텀예외 최대스프레드",
  quality_check_limit: "품질 체크 한도", quality_cache_ttl_sec: "품질 캐시 TTL(초)",
  candidate_retention_sec: "후보 유지(초)",
  min_volume_change_ratio: "최소 거래량변화비", scan_pool_size: "스캔 풀 크기",
  max_intraday_pullback_pct: "최대 장중 눌림", min_recent_up_candles: "최소 양봉 수",
  require_above_vwap: "VWAP 위 필수", max_rsi: "최대 RSI",
  period: "기간", oversold: "과매도", overbought: "과매수", threshold: "임계값",
  fast: "빠른 기간", slow: "느린 기간", signal: "시그널", min_bars: "최소 봉 수",
  deviation_threshold: "이탈 임계값", direction_filter: "방향 필터", ma_period_vr: "MA 기간",
  num_std: "표준편차",
  orb_start: "ORB 시작", orb_end: "ORB 종료",
  pullback_start: "눌림목 시작", pullback_end: "눌림목 종료",
  force_exit_start: "강제청산 시작", force_exit_end: "강제청산 종료",
  min_ratio: "최소 비율", base_ratio: "기본 비율", max_ratio: "최대 비율",
  tier_max_threshold: "Max Tier 기준", tier_base_threshold: "Base Tier 기준",
  rsi_threshold: "RSI 임계값", min_3m_performance: "최소 3개월 성과",
  role: "AI 역할", top_n_candidates: "AI 후보 수",
  rsi_exit_threshold: "RSI 청산 임계값", bollinger_upper_exit: "볼린저 상단 청산",
  vwap_exit: "VWAP 청산", post_partial_vwap_exit: "분할 후 VWAP 청산",
  morning_exit_hour: "오전 청산 시", morning_exit_minute: "오전 청산 분",
  scan_universe_limit: "스캔 범위", min_rsi_momentum_score: "최소 모멘텀 점수",
  orb_candle_count: "ORB 캔들 수", orb_volume_ratio: "ORB 거래량 비율",
  min_signal_count: "최소 신호 수", min_buy_signal_count: "최소 매수 신호",
  max_opposing_signals: "최대 반대 신호", min_data_length: "최소 데이터 수",
  max_daily_entries_per_stock: "종목당 일일 최대 진입",
  loss_reentry_cooldown_minutes: "손실 후 재진입 쿨다운(분)",
  min_top_bid_ask_ratio: "최소 매수/매도 비율",
  min_top3_bid_ask_ratio: "최소 Top3 매수/매도",
  skip_ai: "AI 건너뛰기",
  daily_max_order_amount: "일일 최대 주문액", min_order_interval_sec: "최소 주문 간격(초)",
  consecutive_loss_cooldown_min: "연속 손실 쿨다운(분)",
  same_stock_loss_cooldown_min: "동일종목 손실 쿨다운(분)",
  max_loss_per_stock_per_day: "종목당 일일 최대 손실 횟수",
  // 틱 스크리닝
  min_change_pct: "최소 상승률(%)", min_exec_strength: "최소 체결강도", min_volume_ratio: "최소 거래량비율",
  vwap_drop_block_pct: "VWAP 이탈 차단(%)",
  day_drop_from_high_pct: "당일 고가 대비 이탈 차단(%)",
  day_drop_from_open_pct: "당일 시가 대비 이탈 차단(%)",
  min_day_high_change_pct: "대장주 기준 당일 고가 상승률(%)",
  inactive_prev_day_ratio: "비활성 종목 배제 기준 (전일/20일평균)",
  max_pullback_attempts_per_wave: "1파당 허용 눌림 시도(회)",
  min_5m_up_candles: "5분봉 최소 양봉 수(3중)",
  require_5m_rising_close: "5분봉 종가 상승 요구",
  loss_streak_cooldown_min: "연속 손절 Cooldown 단위(분)",
  loss_streak_hard_limit: "연속 손절 Hard Limit(회)",
  // 틱 신호
  imbalance_ratio: "호가 불균형 비율", impulse_multiplier: "체결 임펄스 배수",
  volume_spike_ratio: "거래량 스파이크 비율", strength_surge_ratio: "수급급변 비율",
  range_min_width_pct: "레인지 최소 폭(%)", range_bottom_threshold: "레인지 하단 기준",
  signal_cooldown_sec: "신호 쿨다운(초)", min_signals: "최소 신호 수", required_signal: "필수 신호",
  // 틱 청산
  tp: "익절(%)", sl: "손절(%)", timeout: "타임아웃(초)",
  no_momentum_sec: "모멘텀 소멸 대기(초)",
  no_momentum_min_loss_pct: "모멘텀 소멸 최소 손실(%)",
  min_sl_ticks: "SL 최소 호가 여유(틱)",
  tp_pct: "익절(%)", sl_pct: "손절(%)", timeout_sec: "타임아웃(초)",
  range_bottom_entry: "구간하단 진입", strength_surge: "수급급변",
  orderbook_imbalance: "호가 불균형", tick_impulse: "체결 임펄스", volume_spike: "거래량 스파이크",
};

const SCAN_ENTRY_KEYS = ["scanner", "screener", "screening", "indicators", "entry_filters", "trading_windows", "tick_screening", "tick_signals", "tick_exit"] as const;
const CUSTOM_KEYS = ["rsi_momentum", "custom", "ai"] as const;

const EXIT_RULE_SECTIONS: {
  key: string;
  label: string;
  desc: string;
  fields: { key: string; label: string; type: "pct" | "negpct" | "int" | "bool" | "select"; options?: string[]; min?: number; max?: number; step?: number; showWhen?: (data: Record<string, unknown>) => boolean }[];
}[] = [
  {
    key: "stop_loss", label: "손절", desc: "매수가 대비 손절 매도 기준",
    fields: [
      { key: "mode", label: "모드", type: "select", options: ["fixed", "atr"] },
      { key: "pct", label: "손절 비율", type: "negpct", min: -30, max: 0, step: 0.5, showWhen: (d) => d.mode !== "atr" },
      { key: "atr_multiplier", label: "ATR 배수", type: "int", min: 0.1, max: 10, step: 0.1, showWhen: (d) => d.mode === "atr" },
      { key: "min_pct", label: "ATR 최소 손절", type: "negpct", min: -30, max: 0, step: 0.5, showWhen: (d) => d.mode === "atr" },
      { key: "max_pct", label: "ATR 최대 손절", type: "negpct", min: -30, max: 0, step: 0.5, showWhen: (d) => d.mode === "atr" },
    ],
  },
  {
    key: "take_profit", label: "익절", desc: "매수가 대비 전량 익절 기준",
    fields: [
      { key: "mode", label: "모드", type: "select", options: ["fixed", "atr"] },
      { key: "pct", label: "익절 비율", type: "pct", min: 0, max: 50, step: 0.5, showWhen: (d) => d.mode !== "atr" },
      { key: "atr_multiplier", label: "ATR 배수", type: "int", min: 0.1, max: 10, step: 0.1, showWhen: (d) => d.mode === "atr" },
    ],
  },
  { key: "partial_take_profit", label: "분할 익절", desc: "단계별 목표가에서 일부 매도", fields: [] },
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
    key: "breakeven_exit", label: "손익분기 매도", desc: "일정 시간 경과 후 수수료·세금 포함 본전 이상이면 청산",
    fields: [
      { key: "trigger_minutes", label: "발동 시간(분)", type: "int", min: 1, max: 60, step: 1 },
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

function getLabel(key: string): string {
  return CONFIG_LABELS[key] ?? key.replace(/_/g, " ");
}

function pctToNum(val: unknown): string {
  if (val == null) return "";
  return String(Math.round(Number(val) * 10000) / 100);
}

function LockedField({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-line/50 bg-surface px-3 py-2.5 opacity-90">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] uppercase tracking-wider text-text-3">{label}</p>
        <Lock size={11} className="text-text-3" />
      </div>
      <p className="mt-1 break-all text-sm text-text-2">{value}</p>
    </div>
  );
}

function ConfigSection({ data, path, onChange }: {
  data: Record<string, any>;
  path: string[];
  onChange: (path: string[], key: string, value: any) => void;
}) {
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  return (
    <div className="space-y-2">
      {Object.entries(data).map(([key, val]) => {
        if (val != null && typeof val === "object" && !Array.isArray(val)) {
          const isOpen = !collapsed[key];
          return (
            <div key={key} className="overflow-hidden rounded-lg border border-line/50">
              <button
                onClick={() => setCollapsed((p) => ({ ...p, [key]: !p[key] }))}
                className="flex w-full items-center gap-2 bg-bg px-3 py-2 text-xs font-semibold text-text-2 transition-colors hover:bg-surface-2"
              >
                {isOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                {getLabel(key)}
              </button>
              {isOpen && (
                <div className="px-3 pb-3 pt-1">
                  <ConfigSection data={val} path={[...path, key]} onChange={onChange} />
                </div>
              )}
            </div>
          );
        }

        if (typeof val === "boolean") {
          return (
            <label key={key} className="flex items-center justify-between rounded-lg bg-bg px-3 py-2 text-xs">
              <span className="text-text-2">{getLabel(key)}</span>
              <button
                onClick={() => onChange(path, key, !val)}
                className={`relative h-5 w-9 rounded-full transition-colors ${val ? "bg-positive" : "bg-line"}`}
              >
                <span className={`absolute top-[3px] block h-3.5 w-3.5 rounded-full bg-white transition-transform ${val ? "translate-x-[18px]" : "translate-x-[3px]"}`} />
              </button>
            </label>
          );
        }

        if (typeof val === "number") {
          return (
            <div key={key} className="rounded-lg bg-bg px-3 py-2">
              <div className="flex items-center justify-between">
                <label className="text-xs text-text-2">{getLabel(key)}</label>
                <input
                  type="number"
                  step="any"
                  value={val}
                  onChange={(e) => {
                    const n = parseFloat(e.target.value);
                    if (!Number.isNaN(n)) onChange(path, key, n);
                  }}
                  className="h-7 w-24 rounded-md border border-line bg-surface px-2 text-right text-xs num transition-colors focus:border-brand focus:outline-none"
                />
              </div>
            </div>
          );
        }

        if (typeof val === "string") {
          return (
            <div key={key} className="rounded-lg bg-bg px-3 py-2">
              <div className="flex items-center justify-between gap-2">
                <label className="shrink-0 text-xs text-text-2">{getLabel(key)}</label>
                <input
                  type="text"
                  value={val}
                  onChange={(e) => onChange(path, key, e.target.value)}
                  className="h-7 flex-1 rounded-md border border-line bg-surface px-2 text-xs transition-colors focus:border-brand focus:outline-none"
                />
              </div>
            </div>
          );
        }

        if (Array.isArray(val)) {
          return (
            <div key={key} className="rounded-lg bg-bg px-3 py-2">
              <label className="mb-1 block text-xs text-text-2">{getLabel(key)}</label>
              <textarea
                value={JSON.stringify(val, null, 2)}
                onChange={(e) => {
                  try { onChange(path, key, JSON.parse(e.target.value)); } catch { /* ignore */ }
                }}
                className="h-20 w-full resize-y rounded-md border border-line bg-surface px-2 py-1 font-mono text-xs focus:border-brand focus:outline-none"
              />
            </div>
          );
        }

        return null;
      })}
    </div>
  );
}

function FieldInput({ field, value, onChange }: {
  field: { key: string; label: string; type: "pct" | "negpct" | "int"; desc: string; min?: number; max?: number; step?: number };
  value: unknown;
  onChange: (v: number) => void;
}) {
  const isPct = field.type === "pct" || field.type === "negpct";
  const displayVal = isPct ? pctToNum(value) : String(value ?? "");
  const displayMin = field.min ?? (field.type === "negpct" ? -100 : 0);
  const displayMax = field.max ?? 100;
  const displayStep = field.step ?? (isPct ? 0.5 : 1);

  const handleChange = (raw: string) => {
    const n = Number(raw);
    if (raw === "" || Number.isNaN(n)) return;
    onChange(isPct ? n / 100 : n);
  };

  return (
    <div className="rounded-lg bg-bg px-3 py-2.5">
      <div className="mb-1.5 flex items-center justify-between">
        <label className="text-xs font-medium text-text-2">{field.label}</label>
        <div className="flex items-center gap-1">
          <input
            type="number"
            min={displayMin}
            max={displayMax}
            step={displayStep}
            value={displayVal}
            onChange={(e) => handleChange(e.target.value)}
            className="h-7 w-20 rounded-md border border-line bg-surface px-2 text-right text-xs num transition-colors focus:border-brand focus:outline-none"
          />
          {isPct && <span className="text-xs text-text-3">%</span>}
          {field.type === "int" && field.key.includes("holdings") && <span className="text-xs text-text-3">개</span>}
          {field.type === "int" && field.key.includes("losses") && <span className="text-xs text-text-3">회</span>}
          {field.type === "int" && field.key.includes("trades") && <span className="text-xs text-text-3">건</span>}
        </div>
      </div>
      <input
        type="range"
        min={displayMin}
        max={displayMax}
        step={displayStep}
        value={Number(displayVal) || 0}
        onChange={(e) => handleChange(e.target.value)}
        className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-line accent-brand"
      />
      <p className="mt-1 text-[10px] text-text-3">{field.desc}</p>
    </div>
  );
}

type ExitRule = Record<string, any>;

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
        <div key={i} className="flex items-center gap-2 rounded-lg bg-bg px-3 py-2">
          <span className="w-14 text-[10px] text-text-3">{i + 1}단계</span>
          <div className="flex-1">
            <label className="text-[10px] text-text-3">목표</label>
            <input type="number" step="0.1" min="0" max="50" value={Math.round(lv.pct * 10000) / 100} onChange={(e) => updateLevel(i, "pct", Number(e.target.value) / 100)} className="h-6 w-full rounded border border-line bg-surface px-2 text-xs num" />
          </div>
          <span className="text-[10px] text-text-3">%</span>
          <div className="flex-1">
            <label className="text-[10px] text-text-3">매도비율</label>
            <input type="number" step="0.01" min="0" max="1" value={lv.sell_ratio} onChange={(e) => updateLevel(i, "sell_ratio", Number(e.target.value))} className="h-6 w-full rounded border border-line bg-surface px-2 text-xs num" />
          </div>
          <button onClick={() => removeLevel(i)} className="ml-1 text-xs text-up hover:text-up/80" title="삭제">&times;</button>
        </div>
      ))}
      <button onClick={addLevel} className="text-xs text-brand hover:text-brand/80">+ 단계 추가</button>
    </div>
  );
}

function ExitRulesEditor({ exitRules, onChange }: { exitRules: ExitRule; onChange: (er: ExitRule) => void }) {
  const update = (section: string, field: string, val: unknown) => {
    const next = { ...exitRules, [section]: { ...exitRules[section], [field]: val } };
    onChange(next);
  };
  const toggleSection = (section: string) => {
    const cur = exitRules[section] || {};
    const next = { ...exitRules, [section]: { ...cur, is_enabled: !cur.is_enabled } };
    if (section === "stop_loss" && cur.is_enabled) {
      if (!confirm("손절을 비활성화하면 무제한 손실이 발생할 수 있습니다. 계속하시겠습니까?")) return;
    }
    onChange(next);
  };

  return (
    <div className="max-h-[60vh] space-y-3 overflow-y-auto pr-1">
      {EXIT_RULE_SECTIONS.map((sec) => {
        const data = exitRules[sec.key];
        if (!data) return null;
        const isEnabled = data.is_enabled ?? false;

        return (
          <div key={sec.key} className={`rounded-lg border transition-colors ${isEnabled ? "border-line bg-surface" : "border-line/50 bg-bg/50 opacity-60"}`}>
            <div className="flex items-center justify-between px-3 py-2.5">
              <div className="flex-1">
                <p className="text-xs font-semibold text-text">{sec.label}</p>
                <p className="text-[10px] text-text-3">{sec.desc}</p>
              </div>
              <button onClick={() => toggleSection(sec.key)} className={`relative h-5 w-9 rounded-full transition-colors ${isEnabled ? "bg-positive" : "bg-line"}`}>
                <span className={`absolute top-[3px] block h-3.5 w-3.5 rounded-full bg-white transition-transform ${isEnabled ? "translate-x-[18px]" : "translate-x-[3px]"}`} />
              </button>
            </div>

            {isEnabled && (
              <div className="space-y-2 border-t border-line/50 px-3 pb-3 pt-2">
                {sec.key === "partial_take_profit" && <PartialLevelsEditor levels={data.levels || []} onChange={(levels) => update(sec.key, "levels", levels)} />}
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {sec.fields.map((f) => {
                    if (f.showWhen && !f.showWhen(data)) return null;
                    if (f.type === "bool") {
                      return (
                        <label key={f.key} className="flex items-center gap-2 rounded-lg bg-bg px-3 py-2 text-xs">
                          <input type="checkbox" checked={!!data[f.key]} onChange={(e) => update(sec.key, f.key, e.target.checked)} className="rounded accent-brand" />
                          {f.label}
                        </label>
                      );
                    }
                    if (f.type === "select") {
                      return (
                        <div key={f.key} className="rounded-lg bg-bg px-3 py-2">
                          <label className="mb-1 block text-[10px] text-text-3">{f.label}</label>
                          <select value={data[f.key] || f.options?.[0]} onChange={(e) => update(sec.key, f.key, e.target.value)} className="h-7 w-full rounded-md border border-line bg-surface px-2 text-xs">
                            {f.options?.map((o) => <option key={o} value={o}>{o}</option>)}
                          </select>
                        </div>
                      );
                    }
                    return <FieldInput key={f.key} field={{ key: f.key, label: f.label, type: f.type as "pct" | "negpct" | "int", desc: "", min: f.min, max: f.max, step: f.step }} value={data[f.key]} onChange={(v) => update(sec.key, f.key, v)} />;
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

export function StrategyEditPanel({ config, onClose }: { config: StrategyConfig; onClose: () => void }) {
  const [editTab, setEditTab] = useState<EditTab>("common");
  const [displayName, setDisplayName] = useState(config.displayName);
  const [sortOrder, setSortOrder] = useState(config.sortOrder ?? 99);
  const [cfg, setCfg] = useState<Record<string, any>>(() => JSON.parse(JSON.stringify(config.config)));
  const [json, setJson] = useState(() => JSON.stringify(config.config, null, 2));
  const [err, setErr] = useState("");

  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (c: Record<string, unknown>) =>
      strategyApi.update(config.id, {
        displayName: displayName.trim() || config.displayName,
        sortOrder,
        config: c as any,
      }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); onClose(); },
  });

  const switchTab = (next: EditTab) => {
    if (editTab === "json" && next !== "json") {
      try { setCfg(JSON.parse(json)); setErr(""); } catch { setErr("유효한 JSON 형식이 아닙니다."); return; }
    } else if (editTab !== "json" && next === "json") {
      setJson(JSON.stringify(cfg, null, 2));
    }
    setEditTab(next);
  };

  const updateField = (key: string, val: unknown) => setCfg((prev) => ({ ...prev, [key]: val }));
  const updateRiskField = (key: string, val: unknown) => setCfg((prev) => ({ ...prev, risk: { ...(prev.risk || {}), [key]: val } }));
  const updateNestedField = (path: string[], key: string, val: unknown) => {
    setCfg((prev) => {
      const next = JSON.parse(JSON.stringify(prev));
      let target = next;
      for (const p of path) {
        if (!target[p] || typeof target[p] !== "object") target[p] = {};
        target = target[p];
      }
      target[key] = val;
      return next;
    });
  };

  const save = () => {
    try {
      const data = editTab === "json" ? JSON.parse(json) : cfg;
      setErr("");
      m.mutate(data);
    } catch {
      setErr("유효한 JSON 형식이 아닙니다.");
    }
  };

  const hasField = (key: string) => key in cfg;
  const hasRisk = cfg.risk && typeof cfg.risk === "object";
  const tabs = EDIT_TABS.filter((tabDef) => tabDef.isVisible(cfg));
  const lockedFields = LOCKED_FIELDS
    .map((field) => ({ ...field, value: field.getValue(config, cfg) }))
    .filter((field) => field.value && field.value !== "-");

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="mb-4 rounded-xl border border-line/60 bg-bg/80 p-3 backdrop-blur">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-[11px] uppercase tracking-wider text-text-3">편집 대상</p>
            <input
              type="text"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="mt-1 h-9 w-full rounded-lg border border-line bg-surface px-3 text-sm font-semibold text-text transition-colors focus:border-brand focus:outline-none"
              placeholder="전략 표시 이름"
            />
          </div>
          <div className="w-full sm:w-28">
            <p className="text-[11px] uppercase tracking-wider text-text-3">정렬 순서</p>
            <input
              type="number"
              min="0"
              max="999"
              step="1"
              value={sortOrder}
              onChange={(e) => setSortOrder(parseInt(e.target.value || "0", 10) || 0)}
              className="mt-1 h-9 w-full rounded-lg border border-line bg-surface px-3 text-sm font-semibold text-text transition-colors focus:border-brand focus:outline-none"
            />
          </div>
          <div className="flex flex-wrap gap-2 text-[11px] text-text-3">
            <span className="rounded-full border border-line/70 bg-surface px-2.5 py-1">
              {String(cfg.strategy_type ?? cfg.strategyType ?? "strategy")}
            </span>
            <span className="rounded-full border border-line/70 bg-surface px-2.5 py-1">
              {config.isActive ? "활성" : "비활성"}
            </span>
          </div>
        </div>
      </div>

      <div className="sticky top-0 z-10 -mx-1 mb-4 border-b border-line/60 bg-surface/95 px-1 pb-3 backdrop-blur">
        <div className="flex gap-1 overflow-x-auto rounded-lg bg-bg p-1">
        {tabs.map((t) => (
          <button key={t.key} onClick={() => switchTab(t.key)} className={`min-w-0 flex-1 whitespace-nowrap rounded-md px-2 py-2 text-xs font-medium transition-colors ${editTab === t.key ? "bg-surface text-text shadow-sm" : "text-text-3 hover:text-text-2"}`}>
            {t.label}
          </button>
        ))}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto pr-1">
      {editTab === "common" && (
        <div className="space-y-5">
          {lockedFields.length > 0 && (
            <div className="rounded-xl border border-line/60 bg-bg p-4">
              <div className="mb-3 flex items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-semibold text-text-2">시스템 정보</p>
                  <p className="mt-0.5 text-[11px] text-text-3">엔진 식별값과 UI에서 직접 수정하지 않는 필드입니다.</p>
                </div>
                <span className="flex items-center gap-1 text-[11px] text-text-3"><Lock size={11} />잠금</span>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {lockedFields.map((field) => (
                  <LockedField key={field.label} label={field.label} value={field.value} />
                ))}
              </div>
            </div>
          )}

          <div>
            <p className="mb-3 text-xs font-semibold text-text-2">기본 파라미터</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {COMMON_FIELDS.filter((f) => hasField(f.key)).map((f) => (
                <FieldInput key={f.key} field={f} value={cfg[f.key]} onChange={(v) => updateField(f.key, v)} />
              ))}
            </div>
          </div>
        </div>
      )}

      {editTab === "position" && cfg.position_sizing && (
        <div className="space-y-5">
          <div>
            <p className="mb-3 text-xs font-semibold text-text-2">포지션 사이징 (종목당 투자 비율)</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              {POSITION_SIZING_FIELDS.map((f) => (
                <div key={f.key}>
                  <label className="mb-1 block text-[11px] text-text-3">{f.label} <span className="text-text-3">({f.desc})</span></label>
                  <div className="flex items-center gap-1">
                    <input type="number" step="0.01" min="0.01" max="1.0" className="ui-input flex-1 text-xs" value={cfg.position_sizing[f.key] ?? 0} onChange={(e) => setCfg((prev) => ({ ...prev, position_sizing: { ...(prev.position_sizing || {}), [f.key]: parseFloat(e.target.value) || 0 } }))} />
                    <span className="w-10 text-right text-[11px] text-text-3">{((cfg.position_sizing[f.key] ?? 0) * 100).toFixed(0)}%</span>
                  </div>
                </div>
              ))}
            </div>
            {POSITION_THRESHOLD_FIELDS.filter((f) => cfg.position_sizing?.[f.key] != null).map((f) => (
              <div key={f.key} className="mt-3">
                <label className="mb-1 block text-[11px] text-text-3">{f.label} <span className="text-text-3">({f.desc})</span></label>
                <input type="number" step="1" min="0" max="100" className="ui-input w-full text-xs" value={cfg.position_sizing[f.key] ?? 0} onChange={(e) => setCfg((prev) => ({ ...prev, position_sizing: { ...(prev.position_sizing || {}), [f.key]: parseInt(e.target.value) || 0 } }))} />
              </div>
            ))}
          </div>
        </div>
      )}

      {editTab === "scan" && (
        <div className="space-y-4">
          {SCAN_ENTRY_KEYS.map((sectionKey) => {
            const sectionData = cfg[sectionKey];
            if (!sectionData || typeof sectionData !== "object") return null;
            return (
              <div key={sectionKey}>
                <p className="mb-2 text-xs font-semibold text-text-2">{SCAN_SECTION_LABELS[sectionKey] ?? sectionKey}</p>
                <ConfigSection data={sectionData} path={[sectionKey]} onChange={updateNestedField} />
              </div>
            );
          })}
          {CUSTOM_KEYS.map((sectionKey) => {
            const sectionData = cfg[sectionKey];
            if (!sectionData || typeof sectionData !== "object") return null;
            return (
              <div key={sectionKey} className="border-t border-line pt-4">
                <p className="mb-2 text-xs font-semibold text-text-2">{CUSTOM_SECTION_LABELS[sectionKey] ?? sectionKey}</p>
                <ConfigSection data={sectionData} path={[sectionKey]} onChange={updateNestedField} />
              </div>
            );
          })}
        </div>
      )}

      {editTab === "exit" && <ExitRulesEditor exitRules={cfg.exit_rules || {}} onChange={(er) => setCfg((prev) => ({ ...prev, exit_rules: er }))} />}

      {editTab === "risk" && hasRisk && (
        <div className="space-y-5">
          <div>
            <p className="mb-3 text-xs font-semibold text-text-2">리스크 관리</p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {RISK_FIELDS.filter((f) => f.key in (cfg.risk || {})).map((f) => (
                <FieldInput key={f.key} field={f} value={cfg.risk[f.key]} onChange={(v) => updateRiskField(f.key, v)} />
              ))}
            </div>
          </div>
          {(() => {
            const definedKeys = new Set(RISK_FIELDS.map((f) => f.key));
            const extraEntries = Object.entries(cfg.risk || {}).filter(([k]) => !definedKeys.has(k));
            if (extraEntries.length === 0) return null;
            return (
              <div className="border-t border-line pt-4">
                <p className="mb-3 text-xs font-semibold text-text-2">추가 리스크 설정</p>
                <ConfigSection data={Object.fromEntries(extraEntries)} path={["risk"]} onChange={updateNestedField} />
              </div>
            );
          })()}
        </div>
      )}

      {editTab === "json" && (
        <div>
          <p className="mb-2 text-xs text-text-3">전략 파라미터, 리스크 관리, AI 프롬프트, 가이드 등 모든 설정을 JSON으로 편집합니다.</p>
          <textarea className="ui-input h-[500px] resize-y font-mono text-xs" value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} />
        </div>
      )}
      </div>

      <div className="mt-4 border-t border-line/60 bg-surface/95 pt-3 backdrop-blur">
        {err && <p className="mb-2 text-sm text-up">{err}</p>}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="secondary" onClick={onClose}>취소</Button>
          <Button onClick={save} disabled={m.isPending}>{m.isPending ? "저장 중..." : "저장"}</Button>
        </div>
      </div>
    </div>
  );
}
