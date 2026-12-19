import { useState, useEffect } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useToastContext } from "./ToastContext";
import {
  getSiteConfig,
  updateSiteConfig,
  getTeamSettings,
  updateTeamSettings,
  getPendingUsers,
  approveUser,
  rejectUser,
} from "../api";
import type { SiteConfigData, Team } from "../types";
import styles from "./Settings.module.css";

interface Props {
  isStaff: boolean;
}

export function Settings({ isStaff }: Props) {
  const queryClient = useQueryClient();
  const { addToast } = useToastContext();

  const { data: siteConfig } = useQuery({
    queryKey: ["site-config"],
    queryFn: getSiteConfig,
  });
  const [brandName, setBrandName] = useState(siteConfig?.club_name ?? "");
  const [gymDuration, setGymDuration] = useState("");
  const [gymMarginBefore, setGymMarginBefore] = useState("");
  const [gymMarginAfter, setGymMarginAfter] = useState("");

  // Sync inputs when server data arrives (query may resolve after mount)
  useEffect(() => {
    if (siteConfig) {
      setBrandName(siteConfig.club_name);
      setGymDuration(String(siteConfig.gym_game_duration_minutes));
      setGymMarginBefore(String(siteConfig.gym_margin_before_minutes));
      setGymMarginAfter(String(siteConfig.gym_margin_after_minutes));
    }
  }, [siteConfig]);

  const siteConfigMutation = useMutation({
    mutationFn: (data: Partial<SiteConfigData>) => updateSiteConfig(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["site-config"] });
    },
    onError: (err) =>
      addToast(err instanceof Error ? err.message : "Failed to save", "error"),
  });

  const saveGymField = (key: keyof SiteConfigData, raw: string) => {
    const value = Number(raw);
    if (raw === "" || !Number.isFinite(value) || value < 0) return;
    siteConfigMutation.mutate({ [key]: value });
  };

  const { data: teams = [], isLoading, error } = useQuery({
    queryKey: ["team-settings"],
    queryFn: getTeamSettings,
  });

  const { data: pendingUsers = [] } = useQuery({
    queryKey: ["pending-users"],
    queryFn: getPendingUsers,
    enabled: isStaff,
  });

  const teamMutation = useMutation({
    mutationFn: ({
      teamId,
      data,
    }: {
      teamId: number;
      data: Partial<Team>;
    }) => updateTeamSettings(teamId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["team-settings"] });
    },
    onError: (err) => {
      addToast(err instanceof Error ? err.message : "Failed to update team settings", "error");
    },
  });

  const approveMutation = useMutation({
    mutationFn: approveUser,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pending-users"] });
    },
    onError: (err) => {
      addToast(err instanceof Error ? err.message : "Failed to approve user", "error");
    },
  });

  const rejectMutation = useMutation({
    mutationFn: rejectUser,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pending-users"] });
    },
    onError: (err) => {
      addToast(err instanceof Error ? err.message : "Failed to reject user", "error");
    },
  });

  if (isLoading) return <p>Loading settings...</p>;
  if (error) return <p className="error">Error: {error.message}</p>;

  const handleChange = (
    teamId: number,
    field: keyof Team,
    value: number | boolean,
  ) => {
    teamMutation.mutate({ teamId, data: { [field]: value } });
  };

  const sorted = [...teams].sort((a, b) => a.name.localeCompare(b.name));

  return (
    <div className={styles.settings}>
      <div className={styles["settings-header"]}>
        <h2>Settings</h2>
      </div>

      <div className={styles["settings-section"]}>
        <h3>Appearance</h3>
        <p className={styles["settings-subtitle"]}>
          Show your club or organization name in the app header and on the
          login screen. Leave empty to show only &quot;Hoops Planner&quot;.
        </p>
        <div className={styles["brand-row"]}>
          <label htmlFor="brand-input">Club / organization name</label>
          <input
            id="brand-input"
            type="text"
            value={brandName}
            placeholder="e.g. Demo Basketball Club"
            disabled={siteConfigMutation.isPending}
            onChange={(e) => setBrandName(e.target.value)}
            onBlur={() => {
              if (brandName.trim() !== (siteConfig?.club_name ?? "")) {
                siteConfigMutation.mutate({ club_name: brandName });
              }
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                siteConfigMutation.mutate({ club_name: brandName });
                e.currentTarget.blur();
              }
            }}
          />
        </div>
      </div>

      <div className={styles["settings-section"]}>
        <h3>Gym Reservations</h3>
        <p className={styles["settings-subtitle"]}>
          Used to check whether your reserved gym time covers every home game.
          A game needs its start time minus the before-margin, plus the game
          duration and the after-margin, inside one reservation block.
        </p>
        <div className={styles["brand-row"]}>
          <label htmlFor="gym-duration">Game duration (minutes)</label>
          <input
            id="gym-duration"
            type="number"
            min={0}
            step={5}
            value={gymDuration}
            disabled={siteConfigMutation.isPending}
            onChange={(e) => setGymDuration(e.target.value)}
            onBlur={() => saveGymField("gym_game_duration_minutes", gymDuration)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.currentTarget.blur();
            }}
          />
        </div>
        <div className={styles["brand-row"]}>
          <label htmlFor="gym-margin-before">Margin before game (minutes)</label>
          <input
            id="gym-margin-before"
            type="number"
            min={0}
            step={5}
            value={gymMarginBefore}
            disabled={siteConfigMutation.isPending}
            onChange={(e) => setGymMarginBefore(e.target.value)}
            onBlur={() => saveGymField("gym_margin_before_minutes", gymMarginBefore)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.currentTarget.blur();
            }}
          />
        </div>
        <div className={styles["brand-row"]}>
          <label htmlFor="gym-margin-after">Margin after game (minutes)</label>
          <input
            id="gym-margin-after"
            type="number"
            min={0}
            step={5}
            value={gymMarginAfter}
            disabled={siteConfigMutation.isPending}
            onChange={(e) => setGymMarginAfter(e.target.value)}
            onBlur={() => saveGymField("gym_margin_after_minutes", gymMarginAfter)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.currentTarget.blur();
            }}
          />
        </div>
      </div>

      <p className={styles["settings-subtitle"]}>
        Configure how many task slots are created per team. Changes
        apply to games imported or created afterwards.
        Parents Responsible lets a team's own members and coaches fill
        Scorer/Timer slots at their own team's games.
      </p>
      <table className={styles["settings-table"]}>
        <thead>
          <tr>
            <th>Team</th>
            <th>Referees (req.)</th>
            <th>Referees (opt.)</th>
            <th>Scorer</th>
            <th>Timer</th>
            <th>24-sec Operator</th>
            <th title="Applies to Scorer and Timer tasks only">Parents Responsible</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((t) => (
            <tr key={t.id}>
              <td className={styles["settings-category"]}>
                <span className={styles["settings-team-name"]}>{t.name}</span>
                <span className={styles["settings-age-category"]}>{t.age_category}</span>
              </td>
              <td>
                <input
                  type="number"
                  min={0}
                  max={4}
                  value={t.required_referees}
                  onChange={(e) =>
                    handleChange(t.id, "required_referees", Math.max(0, Number(e.target.value)))
                  }
                />
              </td>
              <td>
                <input
                  type="number"
                  min={0}
                  max={4}
                  value={t.optional_referees}
                  onChange={(e) =>
                    handleChange(t.id, "optional_referees", Math.max(0, Number(e.target.value)))
                  }
                />
              </td>
              <td>
                <input
                  type="checkbox"
                  checked={t.require_scorer}
                  onChange={(e) => handleChange(t.id, "require_scorer", e.target.checked)}
                />
              </td>
              <td>
                <input
                  type="checkbox"
                  checked={t.require_timer}
                  onChange={(e) => handleChange(t.id, "require_timer", e.target.checked)}
                />
              </td>
              <td>
                <input
                  type="checkbox"
                  checked={t.requires_24_second_operator}
                  onChange={(e) => handleChange(t.id, "requires_24_second_operator", e.target.checked)}
                />
              </td>
              <td>
                <input
                  type="checkbox"
                  checked={t.parent_responsible}
                  onChange={(e) => handleChange(t.id, "parent_responsible", e.target.checked)}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {/* Pending Users — admin only */}
      {isStaff && (
      <div className={styles["settings-section"]}>
        <h3>Pending Users</h3>
        <p className={styles["settings-subtitle"]}>
          Users who have registered and verified their email, awaiting your approval.
        </p>
        {pendingUsers.length === 0 ? (
          <p className={styles["empty-msg"]}>No pending users</p>
        ) : (
          <table className={styles["settings-table"]}>
            <thead>
              <tr>
                <th>Username</th>
                <th>Email</th>
                <th>Registered</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {pendingUsers.map((u) => (
                <tr key={u.id}>
                  <td className={styles["settings-member-name"]}>{u.username}</td>
                  <td>{u.email}</td>
                  <td>{new Date(u.date_joined).toLocaleDateString()}</td>
                  <td className={styles["pending-actions"]}>
                    <button
                      className={styles["btn-approve"]}
                      onClick={() => approveMutation.mutate(u.id)}
                      disabled={approveMutation.isPending}
                    >
                      Approve
                    </button>
                    <button
                      className={styles["btn-reject"]}
                      onClick={() => {
                        if (confirm(`Reject user "${u.username}"?`)) {
                          rejectMutation.mutate(u.id);
                        }
                      }}
                      disabled={rejectMutation.isPending}
                    >
                      Reject
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>      )}    </div>
  );
}
