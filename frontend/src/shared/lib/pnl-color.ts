/** 손익 값에 따른 CSS 클래스 반환 */
export function getPnlClass(value: number, neutral = ""): string {
  if (value > 0) return "c-up";
  if (value < 0) return "c-down";
  return neutral;
}
