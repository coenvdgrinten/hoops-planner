import { useCallback, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getTasksWithAssignments, clearGameAssignments } from "../api";
import type { TaskWithAssignments } from "../types";
import { AlertTriangleIcon, PencilIcon } from "./Icons";
import styles from "./GameCard.module.css";

interface Team {
  name: string;
  age_category: string;
}

interface Props {
  id: number;
  isSelected?: boolean;
  ownTeam: Team;
  opponent: string;
  date: string;
  time: string;
  court: string;
  location?: string;
  half?: string;
  isSelectedTaskId?: number | null;
  onSelectTask: (task: TaskWithAssignments, gameId: number) => void;
  onEditGame: (gameId: number) => void;
}

const TASK_LABELS: Record<string, string> = {
  REFEREE: "REF",
  SCORER: "SCORER",
  TIMER: "TIMER",
  ["24_SECOND_OPERATOR"]: "24 SEC",
};

export function GameCard({
  id,
  isSelected = false,
  ownTeam,
  opponent,
  date,
  time,
  location,
  half,
  isSelectedTaskId,
  onSelectTask,
  onEditGame,
}: Props) {
  const queryClient = useQueryClient();
  const [showClearConfirm, setShowClearConfirm] = useState(false);
  const { data: tasks = [], isLoading } = useQuery({
    queryKey: ["tasks-with-assignments", id],
    queryFn: () => getTasksWithAssignments(id),
  });

  const allAssigned =
    tasks.length > 0 && tasks.every((t) => t.assignments.length > 0);

  const totalAssignments = tasks.reduce(
    (sum, t) => sum + t.assignments.length,
    0
  );

  const handleClear = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      setShowClearConfirm(true);
    },
    []
  );

  const handleClearConfirm = useCallback(() => {
    setShowClearConfirm(false);
    clearGameAssignments(id).then(() => {
      queryClient.invalidateQueries({ queryKey: ["tasks-with-assignments", id] });
      queryClient.invalidateQueries({ queryKey: ["season-stats"] });
    });
  }, [id, queryClient]);

  const handleSelectTask = useCallback(
    (task: TaskWithAssignments) => {
      onSelectTask(task, id);
    },
    [onSelectTask, id]
  );

  const dateObj = new Date(`${date}T${time}`);
  const formattedTime = dateObj.toLocaleTimeString("nl-BE", {
    hour: "2-digit",
    minute: "2-digit",
  });

  const ageBadge = ownTeam.age_category || "MIXED";

  if (isLoading) return <p>Loading tasks...</p>;

  return (
    <div
      id={`game-card-${id}`}
      data-testid={`game-card-${id}`}
      className={`${styles["game-card"]} ${isSelected ? styles.selected : ""}`}
    >
      <div className={styles["game-card-header"]}>
        <div className={styles["game-card-left"]}>
          <div className={styles["game-badges"]}>
            <span data-testid="age-badge" className={styles["age-badge"]}>{ageBadge}</span>
            {half && <span className={styles["half-badge"]}>H{half}</span>}
          </div>
          <div className={styles["game-teams"]}>
            <span className="home">{ownTeam.name}</span>
            <span className="vs">vs. </span>
            <span className="away">{opponent}</span>
          </div>
          <div className={styles["game-meta"]}>
            <span>{formattedTime}</span>
            <span>·</span>
            <span>{location || "Home Gym"}</span>
          </div>
        </div>
        <div className={styles["game-card-right"]}>
          {allAssigned && (
            <span className={styles["staffed-badge"]}>FULLY STAFFED</span>
          )}
          <button
            className={styles["game-edit-btn"]}
            onClick={() => onEditGame(id)}
            title="Edit game"
          >
            <PencilIcon size={13} />
          </button>
          {totalAssignments > 0 && (
            <button
              className={styles["game-clear-btn"]}
              onClick={handleClear}
              title="Clear all assignments"
            >
              ↺
            </button>
          )}
        </div>
      </div>

      <div className={styles["task-chips"]}>
        {[...tasks]
          .sort((a, b) => {
            const order: Record<string, number> = {
              REFEREE: 0,
              SCORER: 1,
              TIMER: 2,
              ["24_SECOND_OPERATOR"]: 3,
            };
            const aOrder = order[a.task_type] ?? 99;
            const bOrder = order[b.task_type] ?? 99;
            if (aOrder !== bOrder) return aOrder - bOrder;
            return a.slot_number - b.slot_number;
          })
          .map((task) => {
          const assigned = task.assignments;
          const label = TASK_LABELS[task.task_type] ?? task.task_type;
          const displayLabel = task.slot_number > 1 ? `${label} #${task.slot_number}` : label;

          // Optional referee slots (e.g. a 2nd ref for X10/X14) are greyed out
          const isOptionalRef =
            task.task_type === "REFEREE" && task.optional;

          const first = assigned[0];
          const displayName = first?.is_parent
            ? `Ouder van ${first.player.first_name} ${first.player.last_name}`
            : first?.player?.full_name;

          // Away day: none of the player's teams (incl. coached) plays on
          // this date (base 2×, scaled by the task's custom multiplier).
          const isAwayDay =
            first?.effective_value === 2 * (task.multiplier ?? 1);
          const hasOtherSameDay = !!first?.has_other_task_same_day;

          // Any assignment invalidated by a roster/schedule change flags the
          // chip (a task can hold more than one player in legacy data).
          const conflicting = assigned.find((a) => a.conflict_reason);
          const conflictReason = conflicting?.conflict_reason ?? null;

          return (
            <div
              data-testid={`task-chip-${task.id}`}
              key={task.id}
              title={conflictReason ? `Conflict: ${conflictReason}` : undefined}
              className={`${styles["task-chip"]} ${
                assigned.length === 0
                  ? isOptionalRef
                    ? styles.optional
                    : styles.unfilled
                  : isAwayDay
                    ? `${styles.filled} ${styles.away}`
                    : styles.filled
              } ${conflictReason ? styles.conflict : ""} ${
                task.needs_replacement ? styles["needs-replacement"] : ""
              } ${
                task.id === isSelectedTaskId ? styles.selected : ""
              }`}
              onClick={() => handleSelectTask(task)}
            >
              <span className={styles["chip-label"]}>
                {(task.multiplier ?? 1) > 1 && (
                  <span
                    className={styles["chip-multiplier"]}
                    title={`Counts ${task.multiplier}× toward the member's effective total`}
                  >
                    {task.multiplier}×
                  </span>
                )}
                {task.needs_replacement && (
                  <span className={styles["replacement-icon"]} title="Needs replacement">
                    !
                  </span>
                )}
                {conflictReason && (
                  <span className={styles["chip-conflict-icon"]}>
                    <AlertTriangleIcon size={11} />
                  </span>
                )}
                {displayLabel}
              </span>
              {assigned.length > 0 ? (
                <span className={styles["chip-player"]}>
                  {displayName}
                  {first?.player?.team?.age_category && (
                    <span className={styles["chip-team"]} title={first.player.team.name}>
                      {first.player.team.age_category}
                    </span>
                  )}
                  {hasOtherSameDay && (
                    <span
                      className={styles["chip-sameday"]}
                      title="Already has another task this day"
                    />
                  )}
                  {!!first?.own_team_game_same_day && (
                    <span
                      className={styles["chip-twogames"]}
                      title={`Two games today: ${first.player.team.name} also plays on this date`}
                    >
                      2 games
                    </span>
                  )}
                  {assigned.length > 1 && <span className={styles["chip-more"]}> +{assigned.length - 1}</span>}
                </span>
              ) : (
                <span className={styles["chip-empty"]}>Click to assign</span>
              )}
            </div>
          );
        })}
      </div>

      {showClearConfirm && (
        <div className="modal-overlay" onClick={() => setShowClearConfirm(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h2>Clear assignments</h2>
            <p>Clear all task assignments for this game?</p>
            <div className="modal-actions">
              <button onClick={() => setShowClearConfirm(false)}>Cancel</button>
              <button onClick={handleClearConfirm}>Clear</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
