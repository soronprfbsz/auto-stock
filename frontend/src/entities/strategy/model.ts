export interface StrategyConfig {
  id: string;
  name: string;
  displayName: string;
  category: string;
  config: Record<string, unknown>;
  isActive: boolean;
}

export interface RsiScanCandidate {
  stockCode: string;
  corpName: string;
  rsi: number;
  isNewCrossover: boolean;
  momentumScore: number;
  performance3m: number;
  bbUpper: number | null;
  aiVerdict: string;
  detail: string;
}

export interface RsiScanResult {
  count: number;
  marketRegime: string;
  candidates: RsiScanCandidate[];
}

export interface EngineParams {
  commissionRate: number;
  taxRate: number;
  evalCooldownSec: number;
  marketOpenBufferMin: number;
  marketCloseExitTime: string;
  minConfidence: number;
}
