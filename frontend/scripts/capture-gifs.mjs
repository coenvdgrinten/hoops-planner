/* global fetch, console, process, localStorage */
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";

const BASE = "http://localhost:5173";
const API = `${BASE}/api`;
const OUT = "../docs/screenshots";

// ffmpeg-static ships a full static ffmpeg (GIF muxer included). The minimal
// ffmpeg bundled with Playwright only encodes webm, so we can't reuse it.
const FFMPEG = createRequire(import.meta.url)("ffmpeg-static");

// Log in as the dev bootstrap admin and return { token, user }.
async function login() {
  const res = await fetch(`${API}/auth/login/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: "admin", password: "admin" }),
  });
  if (res.status !== 200) throw new Error(`login failed: ${res.status}`);
  return res.json();
}

// Record a scripted session and convert it to a palette-optimized GIF.
async function recordGif(gifName, run, auth) {
  const browser = await chromium.launch();
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hoops-gif-"));
  const context = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    recordVideo: { dir, size: { width: 1280, height: 720 } },
  });
  const page = await context.newPage();

  // Dark mode + no guided tour for a clean capture (same seeding as
  // capture-screenshots.mjs).
  await page.addInitScript(
    ({ t, u }) => {
      if (t) {
        localStorage.setItem("auth_token", t);
        localStorage.setItem("auth_user", JSON.stringify(u));
      }
      localStorage.setItem("tour-completed", "1");
      localStorage.setItem("theme", "dark");
    },
    { t: auth?.token ?? null, u: auth?.user ?? null },
  );

  await run(page);

  const video = page.video();
  await page.close();
  await context.close();
  await browser.close();
  const webm = await video.path();

  // Two-pass palette GIF: capture the dominant colors, then map frames onto
  // that palette (bayer dither keeps file size down on flat dark UI).
  execFileSync(
    FFMPEG,
    [
      "-y",
      "-i",
      webm,
      "-vf",
      "fps=12,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
      "-loop",
      "0",
      path.join(OUT, gifName),
    ],
    { stdio: "inherit" },
  );
  fs.rmSync(webm, { force: true });
  fs.rmSync(dir, { recursive: true, force: true });
  console.log(`captured ${gifName}`);
}

async function main() {
  const { token, user } = await login();

  // Planner core loop: open a task, assign the suggested candidate, undo.
  await recordGif(
    "planner.gif",
    async (page) => {
      await page.goto(BASE, { waitUntil: "networkidle" });

      await page.getByRole("button", { name: /Select season/i }).click();
      await page
        .getByRole("button")
        .filter({ hasText: /^\d{4}-\d{4}$/ })
        .first()
        .click();
      await page.waitForTimeout(1800);

      // Open an UNFILLED task slot (fully-staffed tasks reject new
      // assignments — unfilled chips carry an "unfilled" module class).
      const openChip = page
        .locator('[data-testid^="task-chip-"][class*="unfilled"]')
        .first();
      await openChip.click();
      await page.waitForSelector('[data-testid="assignment-panel"]', { timeout: 5000 });
      await page.waitForTimeout(1200); // let candidate suggestions resolve

      // Assign the first suggested candidate.
      await page.locator('[data-testid^="add-candidate-"]').first().click();
      await page.waitForSelector('[data-testid="assignment-toast"]', { timeout: 5000 });
      await page.waitForTimeout(1600); // hold on the confirmation toast

      // Undo so the demo data stays clean, then close the panel.
      await page.locator('button[title="Remove"]').first().click();
      await page.waitForTimeout(1200);
      await page.locator('[data-testid="assignment-panel-close"]').click();
      await page.waitForTimeout(600);
    },
    { token, user },
  );
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});