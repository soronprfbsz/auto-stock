export interface Setting {
    id: string;
    category: string;
    key: string;
    value: Record<string, unknown>;
    description: string | null;
}

export interface TradingRule {
    id: string;
    name: string;
    description: string | null;
    ruleType: string;
    ruleConfig: Record<string, any>;
    priority: number;
    isActive: boolean;
}

export interface EngineParams {
    commissionRate: number;
    taxRate: number;
    aiCallCooldownSec: number;
    marketOpenBufferMin: number;
}
