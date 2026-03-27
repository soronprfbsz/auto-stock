export interface Holding {
    id: string;
    stockCode: string;
    stockName: string;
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
