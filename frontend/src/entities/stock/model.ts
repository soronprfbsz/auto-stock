export interface WatchedStock {
    id: string;
    stockCode: string;
    stockName: string;
    market: string;
    isActive: boolean;
    createdAt: string;
    updatedAt: string;
}

export interface StockPrice {
    stockCode: string;
    stockName: string;
    currentPrice: number;
    changePrice: number;
    changeRate: number;
    volume: number;
    openPrice: number;
    highPrice: number;
    lowPrice: number;
}

export interface ChartPoint {
    datetime: string;
    price: number;
    volume: number;
}
