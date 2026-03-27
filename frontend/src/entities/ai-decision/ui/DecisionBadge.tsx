import Badge from "@/shared/ui/Badge";

const DECISION_MAP: Record<string, { label: string; variant: "success" | "danger" | "warning" }> = {
    buy: { label: "매수", variant: "success" },
    sell: { label: "매도", variant: "danger" },
    hold: { label: "관망", variant: "warning" },
};

interface Props { decision: string; }

export default function DecisionBadge({ decision }: Props) {
    const info = DECISION_MAP[decision] || { label: decision, variant: "warning" as const };
    return <Badge label={info.label} variant={info.variant} />;
}
