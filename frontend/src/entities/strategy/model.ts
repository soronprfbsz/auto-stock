export interface StrategyConfig {
  id: string;
  name: string;
  displayName: string;
  category: string;
  config: Record<string, unknown>;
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
