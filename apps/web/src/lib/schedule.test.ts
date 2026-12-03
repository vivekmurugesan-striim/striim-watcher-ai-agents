import { afterEach, describe, expect, it, vi } from "vitest";

import { describeCron, localTimeHint, parseCron, timeUntil, toCron, type Schedule } from "./schedule";

describe("parseCron", () => {
  it.each<[string, Schedule]>([
    ["*/5 * * * *", { kind: "minutes", every: 5 }],
    ["* * * * *", { kind: "minutes", every: 1 }],
    ["0 * * * *", { kind: "hours", every: 1, minute: 0 }],
    ["15 */6 * * *", { kind: "hours", every: 6, minute: 15 }],
    ["30 2 * * *", { kind: "daily", hour: 2, minute: 30 }],
    ["0 6 * * 1", { kind: "weekly", days: [1], hour: 6, minute: 0 }],
    ["0 6 * * 1-5", { kind: "weekly", days: [1, 2, 3, 4, 5], hour: 6, minute: 0 }],
    ["0 6 * * 5,1,3", { kind: "weekly", days: [1, 3, 5], hour: 6, minute: 0 }],
    ["0 6 * * 7", { kind: "weekly", days: [0], hour: 6, minute: 0 }],
    ["0 6 * * 0-6", { kind: "daily", hour: 6, minute: 0 }],
    ["  0   6 * * 1 ", { kind: "weekly", days: [1], hour: 6, minute: 0 }],
  ])("reads %j", (expr, expected) => {
    expect(parseCron(expr)).toEqual(expected);
  });

  it.each([
    "0 6 1 * *", // day of month
    "0 6 * 1 *", // month
    "0 0-23/2 * * *", // hour range with a step
    "0 6 * * MON", // day names
    "*/5 9-17 * * 1-5", // business hours only
    "61 * * * *",
    "0 24 * * *",
    "0 6 * * 5-1",
    "not cron",
    "",
  ])("keeps %j as a custom schedule", (expr) => {
    expect(parseCron(expr)).toEqual({ kind: "custom", cron: expr.trim() });
  });
});

describe("toCron", () => {
  it.each([
    "*/5 * * * *",
    "* * * * *",
    "0 * * * *",
    "15 */6 * * *",
    "30 2 * * *",
    "0 6 * * 1",
    "0 6 * * 1,2,3,4,5",
    "0 6 1 * *",
  ])("round-trips %j", (expr) => {
    expect(toCron(parseCron(expr))).toBe(expr);
  });

  it("writes a weekly schedule on every day as a daily one", () => {
    expect(toCron({ kind: "weekly", days: [0, 1, 2, 3, 4, 5, 6], hour: 6, minute: 0 })).toBe("0 6 * * *");
  });
});

describe("describeCron", () => {
  it.each([
    ["*/5 * * * *", "Every 5 minutes"],
    ["* * * * *", "Every minute"],
    ["0 * * * *", "Every hour"],
    ["15 */6 * * *", "Every 6 hours, at 15 past"],
    ["30 2 * * *", "Every day at 02:30 UTC"],
    ["0 6 * * 1", "Every Monday at 06:00 UTC"],
    ["0 6 * * 1-5", "Every weekday at 06:00 UTC"],
    ["0 6 * * 0,6", "Every Saturday and Sunday at 06:00 UTC"],
    ["0 6 * * 1,3,5", "Every Monday, Wednesday and Friday at 06:00 UTC"],
    ["0 6 1 * *", "Custom schedule (0 6 1 * *)"],
  ])("%j reads as %j", (expr, text) => {
    expect(describeCron(expr)).toBe(text);
  });
});

describe("timeUntil", () => {
  const now = Date.parse("2026-12-03T10:00:00Z");
  it.each([
    ["2026-12-03T10:00:20Z", "in under a minute"],
    ["2026-12-03T10:04:00Z", "in 4 min"],
    ["2026-12-03T12:00:00Z", "in 2 h"],
    ["2026-12-03T12:05:00Z", "in 2 h 5 min"],
    ["2026-12-07T10:00:00Z", "in 4 days"],
  ])("%s is %j", (iso, text) => {
    expect(timeUntil(iso, now)).toBe(text);
  });
});

describe("localTimeHint", () => {
  // Node re-reads TZ when it changes, so each case can pick its own zone.
  afterEach(() => vi.unstubAllEnvs());
  const day = new Date("2026-12-03T00:00:00Z");

  it("is empty when the viewer is on UTC", () => {
    vi.stubEnv("TZ", "UTC");
    expect(localTimeHint(6, 0, day)).toBe("");
  });

  it.each([
    ["Asia/Kolkata", 6, 0, /^11:30\sAM your time$/],
    ["Asia/Kolkata", 20, 0, /^1:30\sAM your time the next day$/],
    ["America/Los_Angeles", 2, 0, /^6:00\sPM your time the day before$/],
  ])("in %s, %i:%i UTC reads as local time", (tz, hour, minute, expected) => {
    vi.stubEnv("TZ", tz);
    expect(localTimeHint(hour, minute, day)).toMatch(expected);
  });
});
