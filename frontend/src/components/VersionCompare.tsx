import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { compareSeasonVersions } from "../api";
import type {
  CompareMember,
  CompareMovedEntry,
  CompareTaskView,
  ScheduleVersionSummary,
} from "../types";
import styles from "./Planner.module.css";

interface Props {
  seasonId: number;
  versions: ScheduleVersionSummary[];
}

const TASK_LABELS: Record<string, string> = {
  REFEREE: "Referee",
  SCORER: "Scorer",
  TIMER: "Timer",
  ["24_SECOND_OPERATOR"]: "24-sec Operator",
};

function taskTypeLabel(taskType: string): string {
  return TASK_LABELS[taskType] ?? taskType;
}

/** "Sat 18 Oct 14:00 · Court 2 · vs Tantalus" — the scheduling-relevant detail. */
function detailLabel(t: CompareTaskView): string {
  const date = new Date(`${t.date}T${t.time}`).toLocaleDateString("nl-BE", {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
  return `${date} ${t.time} · Court ${t.court} · vs ${t.opponent}`;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

function TaskRow({ t }: { t: CompareTaskView }) {
  return (
    <li className={styles["compare-row"]}>
      <span className={styles["compare-row-type"]}>{taskTypeLabel(t.task_type)}</span>
      <span className={styles["compare-row-detail"]}>{detailLabel(t)}</span>
    </li>
  );
}

function MovedRow({ m }: { m: CompareMovedEntry }) {
  return (
    <li className={`${styles["compare-row"]} ${styles["compare-row-moved"]}`}>
      <span className={styles["compare-row-type"]}>{taskTypeLabel(m.new.task_type)}</span>
      <span className={styles["compare-row-detail"]}>
        <span className={styles["compare-old"]}>{detailLabel(m.old)}</span>
        <span className={styles["compare-arrow"]} aria-hidden>
          →
        </span>
        <span className={styles["compare-new"]}>{detailLabel(m.new)}</span>
      </span>
    </li>
  );
}

function MemberCard({ member }: { member: CompareMember }) {
  return (
    <div className={styles["compare-member"]} data-testid="compare-member">
      <div className={styles["compare-member-head"]}>
        <span className={styles["compare-avatar"]} aria-hidden>
          {initials(member.player_name)}
        </span>
        <span className={styles["compare-member-name"]}>{member.player_name}</span>
        {member.team_name && (
          <span className={styles["compare-member-team"]}>{member.team_name}</span>
        )}
      </div>

      {member.added.length > 0 && (
        <div className={styles["compare-section"]}>
          <h4 className={`${styles["compare-section-title"]} ${styles["compare-added-title"]}`}>
            Added
          </h4>
          <ul className={styles["compare-list"]}>
            {member.added.map((t, i) => (
              <TaskRow key={`a-${i}`} t={t} />
            ))}
          </ul>
        </div>
      )}

      {member.removed.length > 0 && (
        <div className={styles["compare-section"]}>
          <h4 className={`${styles["compare-section-title"]} ${styles["compare-removed-title"]}`}>
            Removed
          </h4>
          <ul className={styles["compare-list"]}>
            {member.removed.map((t, i) => (
              <TaskRow key={`r-${i}`} t={t} />
            ))}
          </ul>
        </div>
      )}

      {member.moved.length > 0 && (
        <div className={styles["compare-section"]}>
          <h4 className={`${styles["compare-section-title"]} ${styles["compare-moved-title"]}`}>
            Moved
          </h4>
          <ul className={styles["compare-list"]}>
            {member.moved.map((m, i) => (
              <MovedRow key={`m-${i}`} m={m} />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function VersionCompare({ seasonId, versions }: Props) {
  // Default: compare the latest saved version against the live schedule.
  // (Only mounted when at least one version exists.)
  const [fromRef, setFromRef] = useState(versions[0] ? `v${versions[0].number}` : "live");
  const [toRef, setToRef] = useState("live");

  const options = [
    { value: "live", label: "Live schedule" },
    ...versions.map((v) => ({
      value: `v${v.number}`,
      label: `v${v.number} — ${new Date(v.created_at).toLocaleString("nl-BE", {
        dateStyle: "medium",
        timeStyle: "short",
      })}`,
    })),
  ];

  const { data, isLoading, error } = useQuery({
    queryKey: ["season-version-compare", seasonId, fromRef, toRef],
    queryFn: () => compareSeasonVersions(seasonId, fromRef, toRef),
    staleTime: 0,
  });

  return (
    <div className={styles["compare"]} data-testid="version-compare">
      <div className={styles["compare-bar"]}>
        <label className={styles["compare-select-wrap"]}>
          <span className={styles["compare-select-label"]}>From</span>
          <select
            data-testid="compare-from"
            className={styles["compare-select"]}
            value={fromRef}
            onChange={(e) => setFromRef(e.target.value)}
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>

        <span className={styles["compare-vs"]} aria-hidden>
          vs
        </span>

        <label className={styles["compare-select-wrap"]}>
          <span className={styles["compare-select-label"]}>To</span>
          <select
            data-testid="compare-to"
            className={styles["compare-select"]}
            value={toRef}
            onChange={(e) => setToRef(e.target.value)}
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {isLoading ? (
        <p className={styles["compare-status"]}>Comparing…</p>
      ) : error ? (
        <p className="error" data-testid="compare-error">
          Couldn't compare these versions — please try again.
        </p>
      ) : data && data.summary.members === 0 ? (
        <div className={styles["compare-empty"]} data-testid="compare-empty">
          <span className={styles["compare-empty-icon"]} aria-hidden>
            ✓
          </span>
          <h3>No differences</h3>
          <p>These two schedules are identical — no tasks were added, removed, or moved.</p>
        </div>
      ) : data ? (
        <>
          <div className={styles["compare-summary"]} data-testid="compare-summary">
            <span className={styles["compare-summary-count"]}>
              {data.summary.members} member{data.summary.members === 1 ? "" : "s"} affected
            </span>
            {data.summary.added > 0 && (
              <span className={`${styles["compare-pill"]} ${styles["compare-pill-added"]}`}>
                +{data.summary.added} added
              </span>
            )}
            {data.summary.removed > 0 && (
              <span className={`${styles["compare-pill"]} ${styles["compare-pill-removed"]}`}>
                −{data.summary.removed} removed
              </span>
            )}
            {data.summary.moved > 0 && (
              <span className={`${styles["compare-pill"]} ${styles["compare-pill-moved"]}`}>
                {data.summary.moved} moved
              </span>
            )}
          </div>

          <div className={styles["compare-members"]}>
            {data.members.map((m) => (
              <MemberCard key={m.player_id} member={m} />
            ))}
          </div>
        </>
      ) : null}
    </div>
  );
}
