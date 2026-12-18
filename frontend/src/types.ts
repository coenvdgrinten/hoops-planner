export interface Season {
  id: number;
  name: string;
}

export type AgeCategory =
  | "X10"
  | "X12"
  | "X14"
  | "X16"
  | "VSE"
  | "M16"
  | "M18"
  | "M22"
  | "MSE";

export interface Team {
  id: number;
  name: string;
  age_category: AgeCategory;
  required_referees: number;
  optional_referees: number;
  require_scorer: boolean;
  require_timer: boolean;
  requires_24_second_operator: boolean;
  parent_responsible: boolean;
  total_tasks: number;
}

export interface Player {
  id: number;
  first_name: string;
  last_name: string;
  full_name: string;
  team: Team;
  is_coach: boolean;
  coached_teams: number[];
  referee_certification: string;
  is_exempt: boolean;
}

export interface Game {
  id: number;
  season: number;
  own_team: Team;
  opponent: string;
  game_type: "HOME" | "AWAY";
  date: string;
  time: string;
  court: string;
  location: string;
  half: string;
}

export interface Task {
  id: number;
  game: Game;
  task_type: string;
  slot_number: number;
  optional: boolean;
  needs_replacement: boolean;
  multiplier: number;
}

export interface TaskWithAssignments {
  id: number;
  game: number;
  task_type: string;
  slot_number: number;
  optional: boolean;
  needs_replacement: boolean;
  multiplier: number;
  assignments: TaskAssignment[];
}

export interface TaskAssignment {
  id: number;
  task: number;
  player: Player;
  assigned_at: string;
  is_parent: boolean;
  effective_value?: number;
  has_other_task_same_day?: boolean;
  /** Why this assignment is no longer valid, or null when valid. */
  conflict_reason?: string | null;
  own_team_game_same_day?: boolean;
}

export interface EligiblePlayer {
  id: number;
  first_name: string;
  last_name: string;
  full_name: string;
  is_coach: boolean;
  team: string;
  eligible: boolean;
}

export interface CandidateDetail {
  player: Player;
  task_count: number;
  at_gym: "before" | "after" | null;
  suggestion_reason: string;
  /** True when the player holds another task on the same date. */
  has_other_task_same_day?: boolean;
}

export interface TeamPlayerEligibility {
  player: Player;
  eligible: boolean;
  ineligible_reason: string | null;
  task_count: number;
  at_gym: "before" | "after" | null;
  /** True when the player holds another task on the same date. */
  has_other_task_same_day?: boolean;
}

export interface TeamEligibility {
  team: Team;
  players: TeamPlayerEligibility[];
  eligible_count: number;
  at_gym_day: boolean;
  total_tasks: number;
}

export interface UpcomingAssignment {
  game_date: string;
  game_time: string;
  own_team: string;
  opponent: string;
  court: string;
  task_type: string;
  slot_number: number;
}

export interface SeasonStats {
  total_games: number;
  total_task_slots: number;
  total_assignments: number;
  fill_rate: number;
  /** Required task slots that still have no assignment. */
  open_task_slots: number;
  /** Open slot count per task type, e.g. { REFEREE: 3, SCORER: 1 }. */
  open_by_task_type: Record<string, number>;
  by_task_type: Record<string, { slots: number; filled: number }>;
  per_team: Record<string, { games: number; assignments: number }>;
  /** Assignments invalidated by roster/schedule changes. */
  conflict_count?: number;
}

export interface LeaderboardEntry {
  player_id: number;
  player_name: string;
  team: string;
  total_tasks: number;
  effective_tasks: number;
  away_day_tasks: number;
  away_day_bonus: number;
  by_type: Record<string, number>;
}

/** A saved schedule version (snapshot) of a season's task schedule. */
export interface ScheduleVersionSummary {
  number: number;
  created_at: string;
  note: string;
  artifact_format: "pdf" | "csv";
  has_artifact: boolean;
}

/** Response of GET /seasons/{id}/versions/. The list key is "versions" (not
 * "results") so the api request() helper doesn't unwrap it as a DRF page. */
export interface SeasonVersionsResponse {
  /** True when the live schedule matches the latest version, false when it
   * has drifted, null when the season has no versions yet. */
  live_matches: boolean | null;
  versions: ScheduleVersionSummary[];
}

/** A single field change inside a "moved" entry (old -> new). */
export interface VersionCompareChange {
  field: string;
  old: unknown;
  new: unknown;
}

/** A task-level entry in a per-member change list. */
export interface VersionCompareEntry {
  task_id: number;
  game_id: number;
  game_date: string | null;
  game_time: string | null;
  game_court: string | null;
  game_half: string | null;
  game_opponent: string | null;
  game_own_team: string | null;
  task_type: string | null;
  slot_number: number | null;
  optional: boolean | null;
  /** Present only on "moved" entries. */
  changes?: VersionCompareChange[];
}

/** Per-member change list from GET /seasons/{id}/versions/compare/. */
export interface VersionCompareMember {
  player_id: number;
  player_name: string;
  added: VersionCompareEntry[];
  removed: VersionCompareEntry[];
  moved: VersionCompareEntry[];
}

/** Response of GET /seasons/{id}/versions/compare/. */
export interface VersionCompareResponse {
  a: string | null;
  b: string | null;
  members: VersionCompareMember[];
}

export interface GymReservation {
  id: number;
  season: number;
  date: string;
  start_time: string;
  end_time: string;
  /** "" = whole gym (all courts), "1" or "2" = a single court. */
  court: string;
  note: string;
}

export interface GymCoverageUncoveredGame {
  game_id: number;
  date: string;
  time: string;
  court: string;
  own_team: string;
  opponent: string;
  required_start: string;
  required_end: string;
}

export interface GymCoverageSurplus {
  reservation_id: number;
  date: string;
  /** Court scope of the source reservation ("" = whole gym). */
  court: string;
  start: string;
  end: string;
  minutes: number;
}

export interface GymCoverage {
  uncovered_games: GymCoverageUncoveredGame[];
  covered_games: number;
  total_home_games: number;
  surplus: GymCoverageSurplus[];
}

export interface SiteConfigData {
  club_name: string;
  gym_game_duration_minutes: number;
  gym_margin_before_minutes: number;
  gym_margin_after_minutes: number;
}

export interface AvailabilityMember {
  id: number;
  name: string;
  is_coach: boolean;
}

export interface AvailabilityAwayGame {
  game_id: number;
  team: Team;
  opponent: string;
  time: string;
  member_count: number;
  members: AvailabilityMember[];
}

export interface AvailabilityDay {
  date: string;
  away_games: AvailabilityAwayGame[];
}
