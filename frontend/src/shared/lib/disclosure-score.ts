export function getDisplayScore(entryScore: number | null, aiScore: number | null): number | null {
  return entryScore ?? aiScore;
}

export function getDisplayScoreScale(entryScore: number | null, aiScore: number | null): 100 | null {
  if (entryScore != null || aiScore != null) return 100;
  return null;
}

export function isPassingDisplayScore(score: number | null, scale: 100 | null): boolean {
  if (score == null || scale == null) return false;
  return score >= 60;
}
