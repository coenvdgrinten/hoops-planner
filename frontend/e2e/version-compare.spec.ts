import { test, expect } from "./fixtures";
import type { Page, APIRequestContext } from "@playwright/test";
import { authenticate, selectSeasonByName, uniqueName, fetchAllPages } from "./helpers";

const API = "/api";

/**
 * Version compare (issue #7): from the Versions tab, pick two states (saved
 * versions and/or the live schedule) and see a per-member list of added,
 * removed, and moved tasks. Read-only.
 */
test.describe("Version compare", () => {
  let seasonName: string;
  let token: string;
  let teamA: string;
  let squad: string;

  test.beforeEach(async ({ request, page }) => {
    token = await authenticate(request, page, uniqueName("vc-"));
    seasonName = uniqueName("Cmp-");
    teamA = uniqueName("Team A");
    // Players sit on a SEPARATE squad: a member cannot be assigned to their
    // own team's game, so they must not share teamA (the game's own_team).
    squad = uniqueName("Squad");
  });

  async function importGame(
    request: APIRequestContext,
    date: string,
    opponent: string,
  ): Promise<number> {
    const res = await request.post(`${API}/seasons/import_schedule/`, {
      headers: { Authorization: `Token ${token}` },
      data: {
        season_name: seasonName,
        csv_text: `date,time,court,home_team,away_team\n${date},14:00,1,${teamA},${opponent}`,
      },
    });
    expect(res.status(), "import_schedule should succeed").toBe(201);
    // Find the game id by its date. (Direct GET — a test season has only a
    // handful of games, well within one page.)
    const gamesRes = await request.get(
      `${API}/games/?season=${await getSeasonId(request)}`,
      { headers: { Authorization: `Token ${token}` } },
    );
    const body = (await gamesRes.json()) as
      | { id: number; date: string }[]
      | { results?: { id: number; date: string }[] };
    const games = Array.isArray(body) ? body : (body.results ?? []);
    return games.find((g) => g.date === date)!.id;
  }

  async function getSeasonId(request: APIRequestContext): Promise<number> {
    const seasons = await fetchAllPages<{ id: number; name: string }>(
      request,
      `${API}/seasons/`,
      token,
    );
    return seasons.find((s) => s.name === seasonName)!.id;
  }

  /** Import one player and return their id. */
  async function importPlayer(
    request: APIRequestContext,
    firstName: string,
    lastName: string,
  ): Promise<number> {
    const res = await request.post(`${API}/players/import_members/`, {
      headers: { Authorization: `Token ${token}` },
      data: {
        csv_text: `first_name,last_name,team,is_coach,referee_certification\n${firstName},${lastName},${squad},False,F`,
        upsert: true,
      },
    });
    expect(res.status(), "import_members should succeed").toBe(201);
    const players = await fetchAllPages<{ id: number; last_name: string }>(
      request,
      `${API}/players/`,
      token,
    );
    return players.find((p) => p.last_name === lastName)!.id;
  }

  /** Assign a player to the SCORER task of a game (no referee cert needed). */
  async function assignScorer(
    request: APIRequestContext,
    gameId: number,
    playerId: number,
  ): Promise<void> {
    const tasksRes = await request.get(`${API}/games/${gameId}/tasks_with_assignments/`, {
      headers: { Authorization: `Token ${token}` },
    });
    const tasks = (await tasksRes.json()) as { id: number; task_type: string }[];
    const scorer = tasks.find((t) => t.task_type === "SCORER")!;
    const res = await request.post(`${API}/assignments/`, {
      headers: { Authorization: `Token ${token}` },
      data: { task_id: scorer.id, player_id: playerId },
    });
    expect(res.status(), "assignment should succeed").toBe(201);
  }

  /** Save a snapshot through the real export dialog. */
  async function saveVersionViaExport(page: Page): Promise<void> {
    await page.getByTestId("export-csv-btn").click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible({ timeout: 10_000 });
    await dialog.getByTestId("save-version-checkbox").check();
    const downloadPromise = page.waitForEvent("download");
    await dialog.getByTestId("pdf-warning-export-btn").click();
    await downloadPromise;
  }

  async function openCompare(page: Page): Promise<void> {
    await page.goto("/");
    await selectSeasonByName(page, seasonName);
    await page.getByTestId("planner-tab-versions").click();
    await page.getByTestId("compare-open").click();
    await expect(page.getByTestId("version-compare")).toBeVisible();
  }

  test("lists added tasks when comparing a version against the live schedule", async ({
    page,
    request,
  }) => {
    // v1: one game, scorer assigned to Alice.
    const game1 = await importGame(request, "2025-10-01", uniqueName("Opp A"));
    const aliceLast = uniqueName("Alice");
    const aliceId = await importPlayer(request, "Alice", aliceLast);
    await assignScorer(request, game1, aliceId);

    await page.goto("/");
    await selectSeasonByName(page, seasonName);
    await saveVersionViaExport(page);

    // Drift: add a second game whose scorer is Bob (a new member).
    const game2 = await importGame(request, "2025-10-08", uniqueName("Opp B"));
    const bobLast = uniqueName("Bob");
    const bobId = await importPlayer(request, "Bob", bobLast);
    await assignScorer(request, game2, bobId);

    await openCompare(page);
    // Default selection is latest version (v1) -> live.
    await expect(page.getByTestId("compare-from")).toHaveValue("v1");
    await expect(page.getByTestId("compare-to")).toHaveValue("live");

    // Bob is the only affected member, with one added task.
    const bobCard = page.getByTestId("compare-member").filter({ hasText: `Bob ${bobLast}` });
    await expect(bobCard).toBeVisible();
    await expect(bobCard.getByText("Added")).toBeVisible();
    await expect(page.getByTestId("compare-summary")).toContainText("1 member affected");
    await expect(page.getByTestId("compare-summary")).toContainText("+1 added");
  });

  test("shows the no-differences empty state when nothing changed", async ({
    page,
    request,
  }) => {
    const game1 = await importGame(request, "2025-10-01", uniqueName("Opp A"));
    const aliceLast = uniqueName("Alice");
    const aliceId = await importPlayer(request, "Alice", aliceLast);
    await assignScorer(request, game1, aliceId);

    await page.goto("/");
    await selectSeasonByName(page, seasonName);
    await saveVersionViaExport(page);

    // Live still matches v1 -> comparing shows no differences.
    await openCompare(page);
    await expect(page.getByTestId("compare-empty")).toBeVisible();
    await expect(page.getByTestId("compare-empty")).toContainText("No differences");
  });
});
