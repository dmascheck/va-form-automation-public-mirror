/**
 * Parse Azure Content Understanding grounding source strings into typed
 * polygons for overlay rendering on a PDF.
 *
 * CU returns one source string per field (or a list of them). The shape is:
 *   D(<page>,<x1>,<y1>,<x2>,<y2>,...,<xN>,<yN>)
 * where page is 1-indexed and coordinates are in inches relative to the
 * page's top-left origin.
 *
 * Example: "D(1,2.94,4.45,4.61,4.46,4.61,4.67,2.94,4.66)"
 *   → page 1, 4-point polygon at roughly (2.94", 4.45") top-left.
 */

export interface GroundingPolygon {
  page: number;
  points: Array<{ x: number; y: number }>;
  /** Bounding rectangle of the polygon (in inches). */
  bbox: { x: number; y: number; width: number; height: number };
}

const POLYGON_RE = /D\(\s*(\d+)\s*,\s*([0-9.,\s-]+)\)/i;

/**
 * Parse a single CU grounding source string. Returns null for unparseable
 * strings instead of throwing, so a single bad row never breaks the UI.
 */
export function parseGroundingSource(source: string): GroundingPolygon | null {
  if (!source || typeof source !== "string") return null;
  const match = POLYGON_RE.exec(source.trim());
  if (!match) return null;

  const page = Number.parseInt(match[1] ?? "0", 10);
  if (!Number.isFinite(page) || page < 1) return null;

  const coords = (match[2] ?? "")
    .split(",")
    .map((s) => Number.parseFloat(s.trim()))
    .filter((n) => Number.isFinite(n));
  if (coords.length < 4 || coords.length % 2 !== 0) return null;

  const points: Array<{ x: number; y: number }> = [];
  for (let i = 0; i < coords.length; i += 2) {
    points.push({ x: coords[i]!, y: coords[i + 1]! });
  }

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const p of points) {
    if (p.x < minX) minX = p.x;
    if (p.y < minY) minY = p.y;
    if (p.x > maxX) maxX = p.x;
    if (p.y > maxY) maxY = p.y;
  }

  return {
    page,
    points,
    bbox: {
      x: minX,
      y: minY,
      width: maxX - minX,
      height: maxY - minY,
    },
  };
}

/**
 * Pull every parseable polygon out of an UploadField.grounding array.
 * The backend wraps each CU "source" string as `{raw: "D(...)"}`, but in
 * future versions it may also surface a structured `polygon` field — handle
 * both shapes.
 */
export function extractFieldPolygons(
  grounding: unknown,
): GroundingPolygon[] {
  if (!Array.isArray(grounding)) return [];
  const out: GroundingPolygon[] = [];
  for (const item of grounding) {
    if (!item || typeof item !== "object") continue;
    const raw = (item as { raw?: unknown }).raw;
    if (typeof raw !== "string") continue;
    const parsed = parseGroundingSource(raw);
    if (parsed) out.push(parsed);
  }
  return out;
}
