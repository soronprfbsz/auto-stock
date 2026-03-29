export interface Trade {
    id: string;
    stockCode: string;
    stockName: string;
    side: "buy" | "sell";
    orderType: "market" | "limit";
    quantity: number;
    price: number;
    totalAmount: number;
    status: "pending" | "submitted" | "filled" | "rejected" | "cancelled";
    aiDecisionId: string | null;
    kisOrderNo: string | null;
    executedAt: string | null;
    createdAt: string;
}

export interface DailyPnl {
    date: string;
    trades: number;
    buyCount: number;
    sellCount: number;
    profit: number;
}

export interface StockStats {
    stockCode: string;
    stockName: string;
    totalTrades: number;
    winCount: number;
    lossCount: number;
    winRate: number;
    totalProfit: number;
}

export interface TradeStats {
    totalTrades: number;
    winCount: number;
    lossCount: number;
    winRate: number;
    totalProfit: number;
    averageProfitRate: number;
    todayTrades: number;
    todayProfit: number;
    aiAccuracy: number;
}
