import Badge from "@/shared/ui/Badge";

const STATUS_MAP: Record<string, { label: string; variant: "success" | "danger" | "warning" | "info" | "default" }> = {
    filled: { label: "체결", variant: "success" },
    pending: { label: "대기", variant: "warning" },
    submitted: { label: "접수", variant: "info" },
    rejected: { label: "거부", variant: "danger" },
    cancelled: { label: "취소", variant: "default" },
};

interface Props { status: string; }

export default function TradeStatusBadge({ status }: Props) {
    const info = STATUS_MAP[status] || { label: status, variant: "default" as const };
    return <Badge label={info.label} variant={info.variant} />;
}
