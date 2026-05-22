import { useQuery } from "@tanstack/react-query";
import { apiClient } from "@/shared/api/client";
import { Badge } from "@/shared/ui/Badge";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Spinner } from "@/shared/ui/Spinner";

interface BlacklistItem {
  stock_code: string;
  stockName: string;
  loss_count?: number;
  kind?: string;
  remaining_sec?: number;
  expires_at?: string;
}

interface BlacklistResponse {
  updatedAt: string | null;
  tradingMode: string;
  lossStreakBlocked: BlacklistItem[];
  lossStreakWarning: BlacklistItem[];
  evaluatorBlocked: BlacklistItem[];
}

function formatRemaining(sec: number | undefined): string {
  if (!sec || sec <= 0) return "-";
  if (sec < 60) return `${sec}초`;
  if (sec < 3600) return `${Math.round(sec / 60)}분`;
  return `${Math.round(sec / 3600)}시간`;
}

function evaluatorKindLabel(kind: string | undefined): string {
  switch (kind) {
    case "low_price":
      return "저가주";
    case "low_tick_rate":
      return "유동성 부족";
    case "change_low":
      return "당일 하락 중";
    case "near_upper_limit":
      return "상한가 근접";
    case "strength_very_low":
      return "체결강도 매우 낮음";
    default:
      return kind ?? "기타";
  }
}

function Section({
  title,
  desc,
  variant,
  items,
  columns,
}: {
  title: string;
  desc: string;
  variant: "danger" | "warning" | "info";
  items: BlacklistItem[];
  columns: { key: keyof BlacklistItem | "display_kind" | "display_remaining"; label: string; className?: string; render?: (item: BlacklistItem) => string | number }[];
}) {
  return (
    <div className="ui-card p-4">
      <div className="flex items-center gap-2 mb-3">
        <Badge variant={variant}>{title}</Badge>
        <span className="text-xs text-text-3">{desc}</span>
        <span className="ml-auto text-xs num text-text-2">{items.length}건</span>
      </div>
      {items.length === 0 ? (
        <p className="text-xs text-text-3">현재 없음</p>
      ) : (
        <div className="space-y-1">
          {items.map((item) => (
            <div
              key={item.stock_code}
              className="flex items-center gap-3 bg-bg rounded-md px-3 py-2 text-xs"
            >
              <span className="font-semibold text-text">{item.stockName || item.stock_code}</span>
              <span className="text-text-3 num">{item.stock_code}</span>
              <div className="ml-auto flex items-center gap-3">
                {columns.map((c) => (
                  <span key={c.key as string} className={c.className ?? "text-text-2 num"}>
                    {c.render ? c.render(item) : (item as any)[c.key] ?? "-"}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function BlacklistContent() {
  const { data, isLoading } = useQuery({
    queryKey: ["scalping-blacklist"],
    queryFn: () => apiClient.get<BlacklistResponse>("/systems/scalping/blacklist").then((r) => r.data),
    refetchInterval: 15_000,
  });

  if (isLoading) return <Spinner />;
  if (!data) return <div className="ui-card"><EmptyState icon="🚫" message="데이터를 불러오지 못했습니다" /></div>;

  const total =
    data.lossStreakBlocked.length + data.lossStreakWarning.length + data.evaluatorBlocked.length;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-xs text-text-3">
          스캘핑 엔진이 당일 진입을 차단한 종목 목록. 새로고침까지 15초 주기 폴링.
        </p>
        <span className="text-[11px] text-text-3">
          {data.updatedAt ? `업데이트 ${new Date(data.updatedAt).toLocaleTimeString("ko-KR")}` : "—"}
        </span>
      </div>

      {total === 0 && (
        <div className="ui-card">
          <EmptyState
            icon="✅"
            message="현재 차단된 종목 없음"
            description="연속 손절/당일 사전 게이트 조건에 해당하는 종목이 없습니다"
          />
        </div>
      )}

      <Section
        title="연속 손절 Cooldown"
        desc="2회부터 단계별 대기(15/30분), 4회 이상 시 당일 종료까지"
        variant="danger"
        items={data.lossStreakBlocked}
        columns={[
          { key: "loss_count", label: "손절 횟수", render: (i) => `${i.loss_count ?? 0}회` },
          {
            key: "display_remaining",
            label: "해제",
            render: (i) => (i.kind === "hard_limit" ? "당일 종료" : formatRemaining(i.remaining_sec)),
          },
        ]}
      />

      <Section
        title="연속 손절 경고"
        desc="손절 1회 상태 — 1회 더 손절하면 Cooldown 진입. 수익 시 리셋."
        variant="warning"
        items={data.lossStreakWarning}
        columns={[
          { key: "loss_count", label: "손절 횟수", render: (i) => `${i.loss_count ?? 0}회` },
        ]}
      />

      <Section
        title="사전 게이트 차단 (당일)"
        desc="저가주·당일 하락·유동성·체결강도 등 당일 인트라데이 사전 게이트로 일시 차단"
        variant="info"
        items={data.evaluatorBlocked}
        columns={[
          { key: "display_kind", label: "사유", render: (i) => evaluatorKindLabel(i.kind) },
          { key: "display_remaining", label: "해제", render: (i) => formatRemaining(i.remaining_sec) },
        ]}
      />
    </div>
  );
}
