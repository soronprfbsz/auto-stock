export interface AiDecision {
    id: string;
    stockCode: string;
    stockName: string | null;
    strategyType: string | null;
    decision: "buy" | "sell" | "hold";
    confidence: number | null;
    indicatorSnapshot: Record<string, unknown>;
    promptText: string;
    responseText: string;
    provider: string;
    model: string;
    tokenUsageInput: number | null;
    tokenUsageOutput: number | null;
    costUsd: number | null;
    decidedAt: string;
    createdAt: string;
}
