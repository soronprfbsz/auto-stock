import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import { Card } from "@/shared/ui/Card";
import { Badge } from "@/shared/ui/Badge";
import { Button } from "@/shared/ui/Button";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";

function InfoCell({
  label,
  value,
  highlight,
}: {
  label: string;
  value: string | number;
  highlight?: boolean;
}) {
  return (
    <div className="py-2.5 px-3 rounded bg-white/[0.03] border border-white/[0.06]">
      <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-tx-3 mb-1">{label}</p>
      <p className={`text-sm num ${highlight ? "text-blue" : "text-tx"}`}>{value}</p>
    </div>
  );
}

function StrategyEditForm({ config, onClose }: { config: StrategyConfig; onClose: () => void }) {
  const [jsonText, setJsonText] = useState(JSON.stringify(config.config, null, 2));
  const [error, setError] = useState("");
  const queryClient = useQueryClient();

  const mutation = useMutation({
    mutationFn: (newConfig: Record<string, unknown>) =>
      strategyApi.update(config.id, { config: newConfig as StrategyConfig["config"] }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["strategy-configs"] });
      onClose();
    },
  });

  const handleSave = () => {
    try {
      const parsed = JSON.parse(jsonText);
      setError("");
      mutation.mutate(parsed);
    } catch {
      setError("유효한 JSON 형식이 아닙니다.");
    }
  };

  return (
    <div className="space-y-4">
      <p className="text-xs text-tx-3">전략 설정을 JSON 형식으로 수정합니다. 저장 시 즉시 반영됩니다.</p>
      <textarea
        className="v-input w-full h-96 font-mono text-sm resize-none"
        value={jsonText}
        onChange={(e) => setJsonText(e.target.value)}
        spellCheck={false}
      />
      {error && <p className="text-sm text-red">{error}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>
          취소
        </Button>
        <Button onClick={handleSave} disabled={mutation.isPending}>
          {mutation.isPending ? "저장 중..." : "저장"}
        </Button>
      </div>
    </div>
  );
}

function StrategyDetailCard({ config }: { config: StrategyConfig }) {
  const [isEditing, setIsEditing] = useState(false);
  const queryClient = useQueryClient();

  const toggleMutation = useMutation({
    mutationFn: () => strategyApi.update(config.id, { isActive: !config.isActive }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["strategy-configs"] }),
  });

  const cfg = config.config as Record<string, any>;
  const indicators = cfg.indicators || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};
  const screener = cfg.screener || {};

  return (
    <>
      <div className="v-card">
        {/* Header */}
        <div className="flex items-center justify-between px-4 py-3.5 border-b border-white/[0.06]">
          <div className="flex items-center gap-2.5">
            <h3 className="text-sm font-semibold text-tx">{config.displayName}</h3>
            <Badge variant={config.isActive ? "live" : "default"}>
              {config.isActive ? "활성" : "비활성"}
            </Badge>
            <Badge variant="info">
              {cfg.strategyType || cfg.strategy_type || config.category}
            </Badge>
          </div>
          <div className="flex gap-2">
            <Button variant="ghost" size="sm" onClick={() => setIsEditing(true)}>
              수정
            </Button>
            <Button
              variant={config.isActive ? "danger" : "primary"}
              size="sm"
              onClick={() => toggleMutation.mutate()}
              disabled={toggleMutation.isPending}
            >
              {toggleMutation.isPending
                ? "변경 중..."
                : config.isActive
                  ? "비활성화"
                  : "활성화"}
            </Button>
          </div>
        </div>

        <div className="p-4 space-y-5">
          {/* Overview Grid */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            <InfoCell label="전략 타입" value={cfg.strategyType || cfg.strategy_type || "-"} />
            <InfoCell label="최소 신호 수" value={cfg.minSignalCount ?? cfg.min_signal_count ?? "-"} />
            <InfoCell label="최소 데이터 길이" value={cfg.minDataLength ?? cfg.min_data_length ?? "-"} />
            <InfoCell label="활성 지표 수" value={`${Object.keys(indicators).length}개`} />
          </div>

          {/* Indicators */}
          {Object.keys(indicators).length > 0 && (
            <div>
              <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-tx-3 mb-2.5">
                기술적 지표
              </p>
              <div className="flex flex-wrap gap-2">
                {Object.entries(indicators).map(([name, params]: [string, any]) => (
                  <div
                    key={name}
                    className="flex items-center gap-2 px-2.5 py-1.5 rounded bg-white/[0.04] border border-white/[0.06]"
                  >
                    <span className="text-xs font-medium text-blue">{name}</span>
                    <span className="text-[11px] text-tx-3 num">
                      {Object.entries(params as Record<string, unknown>)
                        .map(([k, v]) => `${k}=${v}`)
                        .join(", ")}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Exit Rules */}
          {Object.keys(exitRules).length > 0 && (
            <div>
              <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-tx-3 mb-2.5">
                청산 규칙
              </p>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                <InfoCell
                  label="손절 ATR 배수"
                  value={exitRules.stopLossAtrMultiplier ?? exitRules.stop_loss_atr_multiplier ?? "-"}
                />
                <InfoCell
                  label="익절 ATR 배수"
                  value={exitRules.takeProfitAtrMultiplier ?? exitRules.take_profit_atr_multiplier ?? "-"}
                />
                <InfoCell
                  label="최대 손절률"
                  value={
                    (exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct)
                      ? `${((exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct) * 100).toFixed(1)}%`
                      : "-"
                  }
                />
                <InfoCell
                  label="트레일링 스탑"
                  value={
                    (exitRules.trailingStopEnabled ?? exitRules.trailing_stop_enabled) ? "ON" : "OFF"
                  }
                  highlight={!!(exitRules.trailingStopEnabled ?? exitRules.trailing_stop_enabled)}
                />
                <InfoCell
                  label="트레일링 ATR 배수"
                  value={
                    exitRules.trailingStopAtrMultiplier ?? exitRules.trailing_stop_atr_multiplier ?? "-"
                  }
                />
              </div>
            </div>
          )}

          {/* Screener */}
          {Object.keys(screener).length > 0 && (
            <div>
              <p className="text-[10px] font-medium uppercase tracking-[0.06em] text-tx-3 mb-2.5">
                스크리너 설정
              </p>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                <InfoCell
                  label="폴링 간격"
                  value={`${screener.pollingIntervalSec ?? screener.polling_interval_sec ?? 300}초`}
                />
                <InfoCell
                  label="최소 등락률"
                  value={`${screener.minChangeRate ?? screener.min_change_rate ?? 2}%`}
                />
                <InfoCell
                  label="최대 등락률"
                  value={`${screener.maxChangeRate ?? screener.max_change_rate ?? 15}%`}
                />
                <InfoCell
                  label="최대 가격"
                  value={`${((screener.maxPrice ?? screener.max_price ?? 500000) / 10000).toFixed(0)}만원`}
                />
                <InfoCell
                  label="최소 거래량 변화"
                  value={`${screener.minVolumeChangeRate ?? screener.min_volume_change_rate ?? 100}%`}
                />
                <InfoCell
                  label="최대 후보 수"
                  value={`${screener.maxCandidates ?? screener.max_candidates ?? 40}종목`}
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {isEditing && (
        <Modal title={`${config.displayName} 설정 수정`} onClose={() => setIsEditing(false)} size="xl">
          <StrategyEditForm config={config} onClose={() => setIsEditing(false)} />
        </Modal>
      )}
    </>
  );
}

export default function StrategyPage() {
  const { data: configs, isLoading } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
  });

  if (isLoading)
    return (
      <div className="flex justify-center p-12">
        <Spinner size="lg" />
      </div>
    );

  return (
    <div className="space-y-5">
      <div className="animate-enter">
        <h1 className="text-lg font-semibold text-tx">전략 설정</h1>
      </div>

      <div className="space-y-4">
        {configs?.map((cfg, i) => (
          <div key={cfg.id} className={`animate-enter delay-${Math.min(i + 1, 4)}`}>
            <StrategyDetailCard config={cfg} />
          </div>
        ))}
      </div>
    </div>
  );
}
