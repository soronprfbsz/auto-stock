export interface StrategyFunnel {
  strategyType: string;
  strategyLabel: string | null;
  strategyColor: string | null;
  totalScanned: number;
  candidatesFound: number;
  filterPassed: number;
  candidatesPassed: number;
  scanCount: number;
  latestScannedAt: string | null;
}

export interface CandidateSummary {
  stockCode: string;
  stockName: string;
  strategyType: string;
  latestPhase: string;
  latestScore: number | null;
  latestBlockReason: string | null;
  pipelineId: string | null;
  priceAtEvent: number | null;
  latestDetail: string;
  latestCreatedAt: string;
  phaseCount: number;
}
