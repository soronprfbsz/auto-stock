export interface Holding {
    id: string;
    stockCode: string;
    stockName: string;
    strategyType: string;
    quantity: number;
    averageBuyPrice: number;
    createdAt: string;
    updatedAt: string;
}

export interface Balance {
    totalEvalAmount: number;
    totalProfitLoss: number;
    deposit: number;
}

export interface Execution {
    orderNo: string;
    stockCode: string;
    stockName: string;
    strategyType: string | null;
    tradeReason: string | null;
    side: string;
    quantity: number;
    price: number;
    totalAmount: number;
    executedAt: string;
    realizedProfit: number | null;
    realizedProfitRate: number | null;
}

export interface BalanceItem {
    stockCode: string;
    stockName: string;
    strategyType: string | null;
    tradeReason: string | null;
    quantity: number;
    averagePrice: number;
    currentPrice: number;
    evalAmount: number;
    profitLoss: number;
    profitRate: number;
}

export interface TodayTradesSummary {
    buyCount: number;
    sellCount: number;
    buyAmount: number;
    sellAmount: number;
    totalCount: number;
    realizedProfit: number;
    realizedProfitRate: number;
}

export interface AccountBalance {
    initialCapital: number;
    deposit: number;
    orderableCash: number;
    nextDaySettlementAmount: number;
    d2SettlementAmount: number;
    purchaseAmount: number;
    totalEvalAmount: number;
    stockEvalAmount: number;
    totalProfitLoss: number;
    totalProfitRate: number;
    netAsset: number;
    items: BalanceItem[];
}

export interface EquityCurvePoint {
    date: string;
    netAsset: number;
}
