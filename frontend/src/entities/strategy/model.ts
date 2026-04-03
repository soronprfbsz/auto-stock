export interface StrategyConfig {
  id: string;
  name: string;
  displayName: string;
  category: string;
  config: Record<string, unknown>;
  isActive: boolean;
  shortLabel: string | null;
  color: string | null;
  sortOrder: number;
  scanTag: string | null;
}

export interface ScanCandidate {
  stockCode: string;
  corpName: string;
  score: number;
  headline: string;
  detail: string;
  tags: string[];
  isActionable: boolean;
}

export interface ScanResult {
  strategyType: string;
  count: number;
  candidates: ScanCandidate[];
}

export interface EngineParams {
  commissionRate: number;
  taxRate: number;
  evalCooldownSec: number;
  marketOpenBufferMin: number;
  marketCloseExitTime: string;
  minConfidence: number;
}
