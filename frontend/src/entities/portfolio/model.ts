export interface Holding {
    id: string;
    stockCode: string;
    stockName: string;
    strategyType: string;
    quantity: number;
    averageBuyPrice: number;
    totalInvestAmount: number;
    createdAt: string;
    updatedAt: string;
}

export interface Balance {
    totalEvalAmount: number;
    totalProfitLoss: number;
    deposit: number;
}

export interface BalanceItem {
    stockCode: string;
    stockName: string;
    strategyType: string | null;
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
}

export interface AccountBalance {
    initialCapital: number;
    deposit: number;
    purchaseAmount: number;
    totalEvalAmount: number;
    totalProfitLoss: number;
    netAsset: number;
    items: BalanceItem[];
}
