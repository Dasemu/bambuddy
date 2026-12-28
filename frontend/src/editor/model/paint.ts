/**
 * Bambu Studio stores a painted triangle as a string of hex digits, read from
 * the end. Each digit is a node of a tree: its low two bits say into how many
 * pieces the triangle is split (0 = not split), and a piece that is not split
 * has its colour in the high two bits (3 = the colour is 3 + the next digit).
 */

function decodeDominant(paint: string): { split: boolean; state: number } | null {
  let at = paint.length - 1;
  let bad = false;
  const next = () => {
    const digit = at >= 0 ? Number.parseInt(paint[at--], 16) : Number.NaN;
    if (Number.isNaN(digit)) bad = true;
    return digit;
  };
  const areas = new Map<number, number>();
  let split = false;
  const visit = (area: number, depth: number) => {
    const code = next();
    if (bad || depth > 32) {
      bad = true;
      return;
    }
    const sides = code & 3;
    if (sides === 0) {
      let state = code >> 2;
      if (state === 3) state = 3 + next();
      areas.set(state, (areas.get(state) ?? 0) + area);
      return;
    }
    split = true;
    for (let i = 0; i <= sides && !bad; i++) visit(area / (sides + 1), depth + 1);
  };
  visit(1, 0);
  if (bad) return null;
  let state = 0;
  let best = -1;
  for (const [candidate, area] of areas) if (area > best) [state, best] = [candidate, area];
  return { split, state };
}

function encodeWhole(state: number): string {
  if (state === 0) return '';
  if (state < 3) return (state << 2).toString(16).toUpperCase();
  return `${(state - 3).toString(16).toUpperCase()}C`;
}

/** The colour that covers most of a painted triangle; 0 is not painted. */
export function paintState(paint: string): number {
  return decodeDominant(paint)?.state ?? 0;
}

/** Paint for a piece cut out of a painted triangle: the same when it is one
 *  colour, otherwise the colour that covers most of it. */
export function paintForPiece(paint: string): string {
  const decoded = decodeDominant(paint);
  if (!decoded) return '';
  return decoded.split ? encodeWhole(decoded.state) : paint;
}
