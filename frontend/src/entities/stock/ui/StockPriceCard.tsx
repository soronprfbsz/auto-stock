import Card from "@/shared/ui/Card";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";

interface Props {
    stockName: string;
    currentPrice: number;
    changeRate: number;
}

export default function StockPriceCard({ stockName, currentPrice, changeRate }: Props) {
    const isUp = changeRate >= 0;
    return (
        <Card>
            <div className="text-sm text-gray-500">{stockName}</div>
            <div className={`text-xl font-bold ${isUp ? "text-up-600" : "text-down-600"}`}>
                {formatKrw(currentPrice)}
            </div>
            <div className={`text-sm ${isUp ? "text-up-500" : "text-down-500"}`}>
                {formatPercent(changeRate)}
            </div>
        </Card>
    );
}
