import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import type { Holding } from "../model/types";

interface Props { holding: Holding; }

export default function HoldingRow({ holding }: Props) {
    return (
        <tr className="border-b hover:bg-gray-50">
            <td className="px-3 py-2 text-sm font-medium">{holding.stockName}</td>
            <td className="px-3 py-2 text-sm text-gray-600">{holding.stockCode}</td>
            <td className="px-3 py-2 text-sm text-right">{formatQuantity(holding.quantity)}</td>
            <td className="px-3 py-2 text-sm text-right">{formatKrw(holding.averageBuyPrice)}</td>
            <td className="px-3 py-2 text-sm text-right">{formatKrw(holding.quantity * holding.averageBuyPrice)}</td>
        </tr>
    );
}
