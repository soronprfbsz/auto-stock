import { formatKrw } from "@/shared/lib/format-number";

interface PnlTextProps {
    profit: number;
    rate?: number | null;
    className?: string;
}

/** 실현손익 표시 — ▲/▼ ₩금액 (+rate%). 한국식 색상: 이익=빨강(c-up), 손실=하늘색(c-down). */
export function PnlText({ profit, rate, className = "" }: PnlTextProps) {
    const positive = profit >= 0;
    return (
        <span className={`num font-semibold ${positive ? "c-up" : "c-down"} ${className}`}>
            {positive ? "▲" : "▼"} {formatKrw(Math.abs(profit))}
            {rate != null && ` (${rate >= 0 ? "+" : ""}${rate.toFixed(2)}%)`}
        </span>
    );
}
