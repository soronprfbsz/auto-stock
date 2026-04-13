export function getDisplayScore(entryScore: number | null, aiScore: number | null): number | null {
  return entryScore ?? aiScore;
}

export function getDisplayScoreScale(entryScore: number | null, aiScore: number | null): 100 | 30 | null {
  if (entryScore != null) return 100;
  if (aiScore != null) return 30;
  return null;
}

export function isPassingDisplayScore(score: number | null, scale: 100 | 30 | null): boolean {
  if (score == null || scale == null) return false;
  if (scale === 100) return score >= 60;
  return score >= 18;
}
