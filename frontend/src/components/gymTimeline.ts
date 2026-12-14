/**
 * Pure timeline logic for the Gym panel.
 *
 * No React, no DOM — just time arithmetic and interval classification.
 * Extracted so it can be unit-tested without rendering.
 */

import type { Game, GymReservation, SiteConfigData } from "../types";

// ---------------------------------------------------------------------------
// Time utilities
// ---------------------------------------------------------------------------

/** Parse "HH:MM" (or "HH:MM:SS") into minutes since midnight. */
export function toMinutes(t: string): number {
  const [h = 0, m = 0] = t.split(":").map(Number);
  return h * 60 + m;
}

/** Format minutes-since-midnight as "HH:MM". */
export function fmtMin(mins: number): string {
  const h = Math.floor(mins / 60) % 24;
  const m = mins % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

/** Human-friendly duration: "90m", "2h", "1h 30m". */
export function formatDuration(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  if (h === 0) return `${m}m`;
  if (m === 0) return `${h}h`;
  return `${h}h ${m}m`;
}

// ---------------------------------------------------------------------------
// Game window
// ---------------------------------------------------------------------------

/** Required gym window for a game, in minutes since midnight. */
export function gameWindow(
  game: Game,
  cfg: SiteConfigData,
): { start: number; end: number } {
  const t = toMinutes(game.time);
  return {
    start: t - cfg.gym_margin_before_minutes,
    end: t + cfg.gym_game_duration_minutes + cfg.gym_margin_after_minutes,
  };
}

// ---------------------------------------------------------------------------
// Segment types
// ---------------------------------------------------------------------------

export type DaySegKind = "covered" | "surplus" | "needed" | "empty";

export interface DaySegment {
  from: number;
  to: number;
  kind: DaySegKind;
  /** Games whose required window overlaps this slice (for labels/tooltips). */
  games: Game[];
}

/** The two courts a gym can have. Whole-gym bookings apply to both. */
export const COURTS = ["1", "2"] as const;

// ---------------------------------------------------------------------------
// Range & segment building
// ---------------------------------------------------------------------------

/**
 * The shared time span for a match day: the union of every reservation edge
 * and game-window edge across BOTH courts. Both court lanes are drawn over this
 * same range so their time axes line up like a Gantt chart.
 */
export function dayRange(
  reservations: GymReservation[],
  games: Game[],
  cfg: SiteConfigData,
): { start: number; end: number } | null {
  let min = Infinity;
  let max = -Infinity;
  for (const r of reservations) {
    min = Math.min(min, toMinutes(r.start_time));
    max = Math.max(max, toMinutes(r.end_time));
  }
  for (const g of games) {
    if (!g.time) continue;
    const w = gameWindow(g, cfg);
    min = Math.min(min, w.start);
    max = Math.max(max, w.end);
  }
  if (!Number.isFinite(min) || !Number.isFinite(max) || max <= min) return null;
  return { start: min, end: max };
}

/**
 * Classify the slices of a single court's lane over a fixed [rangeStart,
 * rangeEnd) span by sweeping every interval boundary and labelling each slice:
 *
 *   covered = reserved AND used by a game on this court
 *   surplus = reserved but unused (returnable)
 *   needed  = a game on this court needs it but it is NOT reserved
 *   empty   = neither reserved nor needed
 */
export function buildLaneSegments(
  resIntervals: { start: number; end: number }[],
  gameIntervals: { game: Game; start: number; end: number }[],
  rangeStart: number,
  rangeEnd: number,
): DaySegment[] {
  if (rangeEnd <= rangeStart) return [];
  const bounds = new Set<number>([rangeStart, rangeEnd]);
  for (const r of resIntervals) {
    if (r.end > rangeStart && r.start < rangeEnd) {
      bounds.add(Math.max(r.start, rangeStart));
      bounds.add(Math.min(r.end, rangeEnd));
    }
  }
  for (const g of gameIntervals) {
    if (g.end > rangeStart && g.start < rangeEnd) {
      bounds.add(Math.max(g.start, rangeStart));
      bounds.add(Math.min(g.end, rangeEnd));
    }
  }
  const sorted = [...bounds].sort((a, b) => a - b);

  const segments: DaySegment[] = [];
  for (let i = 0; i < sorted.length - 1; i++) {
    const from = sorted[i]!;
    const to = sorted[i + 1]!;
    if (to <= from) continue;
    const mid = (from + to) / 2;
    const inRes = resIntervals.some((r) => r.start <= mid && mid < r.end);
    const overlapping = gameIntervals
      .filter((g) => g.start <= mid && mid < g.end)
      .map((g) => g.game);
    let kind: DaySegKind;
    if (inRes && overlapping.length > 0) kind = "covered";
    else if (inRes) kind = "surplus";
    else if (overlapping.length > 0) kind = "needed";
    else kind = "empty";
    segments.push({ from, to, kind, games: overlapping });
  }
  return segments;
}
