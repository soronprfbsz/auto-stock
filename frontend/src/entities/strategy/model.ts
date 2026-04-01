export interface StrategyConfig {
  id: string;
  name: string;
  displayName: string;
  category: string;
  config: Record<string, unknown>;
  isActive: boolean;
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
  evalCooldownSec: number;
  marketOpenBufferMin: number;
  marketCloseExitTime: string;
  minConfidence: number;
}
