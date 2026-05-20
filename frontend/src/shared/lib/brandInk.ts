/**
 * Pick a readable text color for a given brand fill, based on luminance.
 * Adapted from the Wise UI handoff `app.jsx → brandInk()`.
 */
export function brandInk(hex: string): "#0e0f0c" | "#f4f5ef" {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return "#0e0f0c";
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255);
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return lum > 0.55 ? "#0e0f0c" : "#f4f5ef";
}
