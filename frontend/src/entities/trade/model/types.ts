export interface Trade {
    id: string;
    stockCode: string;
    stockName: string;
    side: "buy" | "sell";
    orderType: "market" | "limit";
    quantity: number;
    price: number;
    totalAmount: number;
    status:
        | "pending"
        | "submitted"
        | "filled"
        | "simulated"
        | "unconfirmed"
        | "rejected"
        | "cancelled";
    strategyType: string | null;
    tradeReason: string | null;
    aiDecisionId: string | null;
    kisOrderNo: string | null;
    executedAt: string | null;
    createdAt: string;
    realizedProfit: number | null;
    realizedProfitRate: number | null;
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
    strategyType: string | null;
    strategyTypes: string[];
    lastSellAt: string | null;
    totalTrades: number;
    totalOrders: number;
    buyCount: number;
    sellCount: number;
    winCount: number;
    lossCount: number;
    winRate: number;
    totalProfit: number;
    profitRate: number;
    avgBuyPrice: number;
    avgSellPrice: number;
}

export interface TradeStats {
    totalTrades: number;
    totalOrders: number;
    winCount: number;
    lossCount: number;
    winRate: number;
    totalProfit: number;
    totalProfitRate: number;
    averageProfitRate: number;
    todayTrades: number;
    todayOrders: number;
    todayProfit: number;
    todayProfitRate: number;
}
