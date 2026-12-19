import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getReservations, getGymCoverage, getGames, getSiteConfig } from "../api";
import type { GymReservation, Season } from "../types";
import { AlertTriangleIcon, CalendarIcon, CheckIcon, PencilIcon, PlusIcon, TrashIcon } from "./Icons";
import { ReservationModal } from "./ReservationModal";
import {
  COURTS,
  buildLaneSegments,
  dayRange,
  fmtMin,
  formatDuration,
  gameWindow,
  toMinutes,
  type DaySegment,
} from "./gymTimeline";
import styles from "./GymPanel.module.css";

interface Props {
  season: Season;
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

interface DayTimelineProps {
  range: { start: number; end: number };
  lanes: { court: string; segments: DaySegment[] }[];
  uncoveredCount: number;
  surplusMin: number;
}

/** Per-court Gantt-style timeline with shared time axis and summary. */
function DayTimeline({ range, lanes, uncoveredCount, surplusMin }: DayTimelineProps) {
  const { start: rangeStart, end: rangeEnd } = range;
  const rangeTotal = Math.max(1, rangeEnd - rangeStart);

  // Shared ticks at every boundary across both court lanes.
  const boundSet = new Set<number>([rangeStart, rangeEnd]);
  for (const lane of lanes)
    for (const s of lane.segments) boundSet.add(s.from);
  const bounds = [...boundSet].sort((a, b) => a - b);
  const ticks = bounds.map((b) => ({
    pos: ((b - rangeStart) / rangeTotal) * 100,
    label: fmtMin(b),
  }));

  return (
    <div className={styles.timeline}>
      <div className={styles.lanes}>
        {lanes.map((lane) => (
          <LaneBar key={lane.court} court={lane.court} segments={lane.segments} rangeTotal={rangeTotal} />
        ))}

        {/* Shared tick marks aligned under both lanes */}
        <div className={styles.lane}>
          <span className={styles["lane-label"]} />
          <div className={styles["lane-track"]}>
            <div className={styles["timeline-ticks"]}>
              {ticks.map((t, i) => (
                <span
                  key={i}
                  className={`${styles.tick} ${i === 0 ? styles["tick--first"] : ""} ${i === ticks.length - 1 ? styles["tick--last"] : ""}`}
                  style={{ left: `${t.pos}%`, transform: i === 0 ? "none" : i === ticks.length - 1 ? "translateX(-100%)" : "translateX(-50%)" }}
                >
                  {t.label}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Summary line */}
      <div className={styles["day-summary"]}>
        {uncoveredCount > 0 ? (
          <span className={styles["summary-needed"]}>
            <AlertTriangleIcon size={12} />
            {uncoveredCount}{" "}
            {uncoveredCount === 1 ? "game needs" : "games need"} a reservation
          </span>
        ) : (
          <span className={styles["summary-ok"]}>
            <CheckIcon size={12} /> Fully covered
          </span>
        )}
        {surplusMin > 0 && (
          <span className={styles["summary-surplus"]}>
            {formatDuration(surplusMin)} returnable
          </span>
        )}
      </div>
    </div>
  );
}

/** A single court's lane: a horizontal bar of classified time segments. */
function LaneBar({
  court,
  segments,
  rangeTotal,
}: {
  court: string;
  segments: DaySegment[];
  rangeTotal: number;
}) {
  // Label each game once, at its leftmost slice in this lane.
  const labeled = new Set<number>();

  return (
    <div className={styles.lane}>
      <span className={styles["lane-label"]}>Court {court}</span>
      <div className={styles["lane-track"]}>
        <div className={styles["timeline-bar"]}>
          {segments.map((seg, i) => {
            const pct = ((seg.to - seg.from) / rangeTotal) * 100;
            const { cls, label, title, labelCls } = getSegmentDisplay(seg, pct, labeled);

            return (
              <div
                key={i}
                className={`${styles.seg} ${cls}`}
                style={{ width: `${pct}%` }}
                title={title}
              >
                {pct > 8 && label && (
                  <span className={`${styles["seg-label"]} ${labelCls}`}>
                    {label}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** Compute the display properties (CSS class, label, tooltip) for a segment. */
function getSegmentDisplay(
  seg: DaySegment,
  pct: number,
  labeled: Set<number>,
): { cls: string; label: string; title: string; labelCls: string } {
  const cls =
    seg.kind === "covered"
      ? styles["seg-covered"] ?? ""
      : seg.kind === "surplus"
        ? styles["seg-surplus"] ?? ""
        : seg.kind === "needed"
          ? styles["seg-needed"] ?? ""
          : styles["seg-empty"] ?? "";

  let label = "";
  let title = `${fmtMin(seg.from)}–${fmtMin(seg.to)}`;
  let labelCls = "";

  if (seg.kind === "covered" || seg.kind === "needed") {
    title = seg.games
      .map((g) => `${g.own_team.name} ${g.time} vs ${g.opponent}`)
      .join("\n");
    const fresh = seg.games.find((g) => !labeled.has(g.id));
    if (fresh) {
      label = `${fresh.own_team.name.replace(/^Demo\s*/, "")} ${fresh.time.slice(0, 5)}`;
      if (pct > 8) labeled.add(fresh.id);
    }
    if (seg.kind === "needed") labelCls = styles["seg-label--needed"] ?? "";
  } else if (seg.kind === "surplus") {
    label = "SURPLUS";
    title = `Returnable: ${fmtMin(seg.from)}–${fmtMin(seg.to)}`;
    labelCls = styles["seg-label--surplus"] ?? "";
  } else {
    title = `Free: ${fmtMin(seg.from)}–${fmtMin(seg.to)}`;
  }

  return { cls, label, title, labelCls };
}

// ---------------------------------------------------------------------------
// Date group card
// ---------------------------------------------------------------------------

interface DayGroup {
  date: string;
  dayReservations: GymReservation[];
  dayUncovered: { date: string }[];
  lanes: { court: string; segments: DaySegment[] }[];
  range: { start: number; end: number } | null;
  totalReservedMin: number;
  daySurplusMin: number;
}

interface DateGroupCardProps {
  group: DayGroup;
  onOpenModal: (state: { reservation?: GymReservation; date?: string }) => void;
}

/** One date's card: header badge, reservation pills, timeline, quick-add. */
function DateGroupCard({ group, onOpenModal }: DateGroupCardProps) {
  const dateObj = new Date(`${group.date}T00:00`);
  const formattedDate = dateObj.toLocaleDateString("nl-BE", {
    weekday: "long",
    day: "numeric",
    month: "long",
  });

  return (
    <div className={styles["date-group"]}>
      <div className={styles["date-header"]}>
        <span className={styles["date-label"]}>
          <CalendarIcon size={16} />
          {formattedDate}
        </span>
        {group.dayUncovered.length > 0 ? (
          <span className={`${styles.badge} ${styles["badge-danger"]}`}>
            {group.dayUncovered.length}{" "}
            {group.dayUncovered.length === 1 ? "game" : "games"} uncovered
          </span>
        ) : group.dayReservations.length > 0 ? (
          <span className={styles.badge}>
            {group.dayReservations.length}{" "}
            {group.dayReservations.length === 1 ? "slot" : "slots"} ·{" "}
            {formatDuration(group.totalReservedMin)} reserved
          </span>
        ) : null}
      </div>

      {/* Reservation management pills */}
      {group.dayReservations.length > 0 && (
        <div className={styles["res-pills"]}>
          {group.dayReservations.map((res) => (
            <div key={res.id} className={styles["res-pill"]}>
              <span className={styles["res-pill-time"]}>
                {res.start_time.slice(0, 5)}–{res.end_time.slice(0, 5)}
              </span>
              {res.note && <span className={styles["res-pill-note"]}>{res.note}</span>}
              <span className={styles["res-pill-actions"]}>
                <button
                  className={styles["icon-btn-sm"]}
                  title="Edit reservation"
                  onClick={() => onOpenModal({ reservation: res })}
                >
                  <PencilIcon size={13} />
                </button>
                <button
                  className={`${styles["icon-btn-sm"]} ${styles.danger}`}
                  title="Delete reservation"
                  onClick={() => onOpenModal({ reservation: res })}
                >
                  <TrashIcon size={13} />
                </button>
              </span>
            </div>
          ))}
        </div>
      )}

      {/* Per-court day timeline */}
      {group.range && (
        <DayTimeline
          range={group.range}
          lanes={group.lanes}
          uncoveredCount={group.dayUncovered.length}
          surplusMin={group.daySurplusMin}
        />
      )}

      {/* Quick add for dates that still need coverage */}
      {group.dayUncovered.length > 0 && (
        <button
          className={styles["add-for-date"]}
          onClick={() => onOpenModal({ date: group.date })}
        >
          <PlusIcon size={14} /> Add reservation for this date
        </button>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main panel
// ---------------------------------------------------------------------------

export function GymPanel({ season }: Props) {
  const [modalState, setModalState] = useState<
    { reservation?: GymReservation; date?: string } | null
  >(null);

  // --- Data fetching ---
  const { data: reservations = [], isLoading } = useQuery({
    queryKey: ["reservations", season.id],
    queryFn: () => getReservations(season.id),
  });

  const { data: coverage } = useQuery({
    queryKey: ["gym-coverage", season.id],
    queryFn: () => getGymCoverage(season.id),
  });

  const { data: allGames = [] } = useQuery({
    queryKey: ["games", season.id],
    queryFn: () => getGames(season.id),
  });

  const { data: siteConfig } = useQuery({
    queryKey: ["site-config"],
    queryFn: getSiteConfig,
  });

  // --- Derived data ---
  const homeGames = useMemo(
    () => allGames.filter((g) => g.game_type !== "AWAY"),
    [allGames],
  );

  const groups = useMemo<DayGroup[]>(() => {
    if (!siteConfig) return [];
    const dates = new Set<string>();
    for (const r of reservations) dates.add(r.date);
    for (const g of coverage?.uncovered_games ?? []) dates.add(g.date);

    return [...dates].sort().map((date) => {
      const dayReservations = reservations.filter((r) => r.date === date);
      const dayUncovered = (coverage?.uncovered_games ?? []).filter((g) => g.date === date);
      const dayGames = homeGames.filter((g) => g.date === date);
      const range = dayRange(dayReservations, dayGames, siteConfig);

      const lanes = COURTS.map((court) => {
        const resIntervals = dayReservations
          .filter((r) => !r.court || r.court === court)
          .map((r) => ({ start: toMinutes(r.start_time), end: toMinutes(r.end_time) }));
        const gameIntervals = dayGames
          .filter((g) => g.time && (g.court || "1") === court)
          .map((g) => ({ game: g, ...gameWindow(g, siteConfig) }));
        const segments = range
          ? buildLaneSegments(resIntervals, gameIntervals, range.start, range.end)
          : [];
        return { court, segments };
      });

      const totalReservedMin = dayReservations.reduce(
        (sum, r) => sum + (toMinutes(r.end_time) - toMinutes(r.start_time)),
        0,
      );
      const daySurplusMin = (coverage?.surplus ?? [])
        .filter((s) => s.date === date)
        .reduce((sum, s) => sum + s.minutes, 0);

      return { date, dayReservations, dayUncovered, lanes, range, totalReservedMin, daySurplusMin };
    });
  }, [reservations, coverage, homeGames, siteConfig]);

  if (isLoading) return <p>Loading reservations...</p>;

  const totalSurplusMin = (coverage?.surplus ?? []).reduce((s, x) => s + x.minutes, 0);

  return (
    <div className={styles["gym-panel"]}>
      <div className={styles["gym-header"]}>
        <div>
          <h2 className={styles["gym-title"]}>Gym Reservations</h2>
          {coverage && (
            <p className={styles["gym-subtitle"]}>
              {coverage.covered_games} of {coverage.total_home_games} home games covered
              {totalSurplusMin > 0 && ` · ${formatDuration(totalSurplusMin)} returnable`}
            </p>
          )}
        </div>
        <button className={styles["btn-add"]} onClick={() => setModalState({})}>
          + Add Reservation
        </button>
      </div>

      {groups.length === 0 ? (
        <p className={styles["empty-msg"]}>
          No reservations yet. Click "+ Add Reservation" to book the gym.
        </p>
      ) : (
        groups.map((group) => (
          <DateGroupCard key={group.date} group={group} onOpenModal={setModalState} />
        ))
      )}

      {modalState && (
        <ReservationModal
          reservation={modalState.reservation}
          seasonId={season.id}
          defaultDate={modalState.date}
          onClose={() => setModalState(null)}
          onSuccess={() => setModalState(null)}
        />
      )}
    </div>
  );
}
