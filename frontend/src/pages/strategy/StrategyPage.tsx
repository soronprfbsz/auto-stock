import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api";
import type { StrategyConfig } from "@/entities/strategy/model";
import { Badge } from "@/shared/ui/Badge";
import { Button } from "@/shared/ui/Button";
import { Spinner } from "@/shared/ui/Spinner";
import { Modal } from "@/shared/ui/Modal";
import { EmptyState } from "@/shared/ui/EmptyState";

export default function StrategyPage() {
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

      {/* 매매 전략 - 단일 선택 */}
      <section className="animate-in delay-1">
        <h2 className="text-sm font-semibold text-tx-2 mb-3">매매 전략 <span className="text-tx-3 font-normal">— 하나만 선택 가능</span></h2>
        <div className="grid gap-3">
          {strategies.length === 0 ? (
            <div className="ui-card"><EmptyState icon="⚙️" message="전략이 없습니다" description="전략 설정이 로드되지 않았습니다" /></div>
          ) : strategies.map((cfg) => (
            <StrategyCard
              key={cfg.id}
              config={cfg}
              onActivate={() => activateMutation.mutate(cfg.id)}
              onEdit={() => setEditTarget(cfg)}
              isActivating={activateMutation.isPending}
            />
          ))}
        </div>
      </section>

      {/* 리스크 관리 - 독립 토글 */}
      <section className="animate-in delay-2">
        <h2 className="text-sm font-semibold text-tx-2 mb-3">리스크 관리</h2>
        <div className="grid gap-3">
          {risks.length === 0 ? (
            <div className="ui-card"><EmptyState icon="🛡️" message="리스크 설정이 없습니다" description="리스크 관리 설정이 로드되지 않았습니다" /></div>
          ) : risks.map((cfg) => (
            <RiskCard
              key={cfg.id}
              config={cfg}
              onToggle={() => toggleRiskMutation.mutate({ id: cfg.id, isActive: !cfg.isActive })}
              onEdit={() => setEditTarget(cfg)}
            />
          ))}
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

function StrategyCard({ config, onActivate, onEdit, isActivating }: { config: StrategyConfig; onActivate: () => void; onEdit: () => void; isActivating: boolean }) {
  const cfg = config.config as Record<string, any>;
  const indicators = cfg.indicators || {};
  const exitRules = cfg.exitRules || cfg.exit_rules || {};

  return (
    <div className={`ui-card p-5 ${config.isActive ? "!border-blue/40" : ""}`}>
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <h3 className="font-semibold">{config.displayName}</h3>
          {config.isActive ? (
            <Badge variant="info">사용 중</Badge>
          ) : (
            <Badge variant="default">미사용</Badge>
          )}
        </div>
        <div className="flex gap-1.5">
          <Button variant="ghost" size="sm" onClick={onEdit}>수정</Button>
          {!config.isActive && (
            <Button size="sm" onClick={onActivate} disabled={isActivating}>
              {isActivating ? "변경 중..." : "사용하기"}
            </Button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-2 mb-4">
        <Stat label="전략 타입" value={cfg.strategyType || cfg.strategy_type || "-"} />
        <Stat label="최소 신호" value={cfg.minSignalCount ?? cfg.min_signal_count ?? "-"} />
        <Stat label="최소 데이터" value={cfg.minDataLength ?? cfg.min_data_length ?? "-"} />
        <Stat label="지표 수" value={`${Object.keys(indicators).length}개`} />
      </div>

      {Object.keys(indicators).length > 0 && (
        <div className="mb-4">
          <p className="text-[11px] text-tx-3 uppercase tracking-wider mb-2">지표</p>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(indicators).map(([name, params]: [string, any]) => (
              <span key={name} className="px-2 py-1 text-xs bg-bg rounded-md text-tx-2">
                <span className="text-blue">{name}</span>
                <span className="text-tx-3 ml-1">{Object.entries(params).map(([k, v]) => `${k}:${v}`).join(" ")}</span>
              </span>
            ))}
          </div>
        </div>
      )}

      {Object.keys(exitRules).length > 0 && (
        <div>
          <p className="text-[11px] text-tx-3 uppercase tracking-wider mb-2">청산 규칙</p>
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-5 gap-2">
            <Stat label="손절 ATR" value={`\u00d7${exitRules.stopLossAtrMultiplier ?? exitRules.stop_loss_atr_multiplier ?? "-"}`} />
            <Stat label="익절 ATR" value={`\u00d7${exitRules.takeProfitAtrMultiplier ?? exitRules.take_profit_atr_multiplier ?? "-"}`} />
            <Stat label="최대 손절" value={exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct ? `${((exitRules.maxStopLossPct ?? exitRules.max_stop_loss_pct) * 100).toFixed(1)}%` : "-"} />
            <Stat label="트레일링" value={(exitRules.trailingStopEnabled ?? exitRules.trailing_stop_enabled) ? "ON" : "OFF"} />
            <Stat label="트레일링 ATR" value={`\u00d7${exitRules.trailingStopAtrMultiplier ?? exitRules.trailing_stop_atr_multiplier ?? "-"}`} />
          </div>
        </div>
      )}
    </div>
  );
}

function RiskCard({ config, onToggle, onEdit }: { config: StrategyConfig; onToggle: () => void; onEdit: () => void }) {
  const cfg = config.config as Record<string, any>;

  return (
    <div className="ui-card p-5">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <h3 className="font-semibold">{config.displayName}</h3>
          <Badge variant={config.isActive ? "success" : "default"}>{config.isActive ? "활성" : "비활성"}</Badge>
        </div>
        <div className="flex gap-1.5">
          <Button variant="ghost" size="sm" onClick={onEdit}>수정</Button>
          <Button variant={config.isActive ? "danger" : "primary"} size="sm" onClick={onToggle}>
            {config.isActive ? "비활성화" : "활성화"}
          </Button>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
        {Object.entries(cfg).map(([key, val]) => (
          <Stat key={key} label={key.replace(/_/g, " ")} value={String(val)} />
        ))}
      </div>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="py-1.5 px-2.5 rounded-md bg-bg">
      <p className="text-[10px] text-tx-3 mb-0.5">{label}</p>
      <p className="text-sm num">{value}</p>
    </div>
  );
}

function EditForm({ config, onClose }: { config: StrategyConfig; onClose: () => void }) {
  const [json, setJson] = useState(JSON.stringify(config.config, null, 2));
  const [err, setErr] = useState("");
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (c: Record<string, unknown>) => strategyApi.update(config.id, { config: c as any }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["strategy-configs"] }); onClose(); },
  });
  const save = () => {
    try { const p = JSON.parse(json); setErr(""); m.mutate(p); }
    catch { setErr("유효한 JSON 형식이 아닙니다."); }
  };
  return (
    <div className="space-y-4">
      <textarea className="ui-input h-96 font-mono text-sm resize-none" value={json} onChange={(e) => setJson(e.target.value)} spellCheck={false} />
      {err && <p className="text-sm text-red">{err}</p>}
      <div className="flex gap-2 justify-end">
        <Button variant="secondary" onClick={onClose}>취소</Button>
        <Button onClick={save} disabled={m.isPending}>{m.isPending ? "저장 중..." : "저장"}</Button>
      </div>
    </div>
  );
}
