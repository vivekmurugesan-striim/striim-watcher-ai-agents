/**
 * Agent schedules are stored as 5-field cron expressions, evaluated in UTC by
 * the scheduler. This module turns the common shapes into a structured
 * schedule the UI can edit and describe, and back into cron. Anything it
 * doesn't recognise is kept as a "custom" schedule with the raw expression.
 */

export type Schedule =
  | { kind: "minutes"; every: number }
  | { kind: "hours"; every: number; minute: number }
  | { kind: "daily"; hour: number; minute: number }
  | { kind: "weekly"; days: number[]; hour: number; minute: number }
  | { kind: "custom"; cron: string };

export type ScheduleKind = Schedule["kind"];

/** Steps that divide the hour/day evenly, so runs stay evenly spaced. */
export const MINUTE_STEPS = [1, 2, 3, 5, 10, 15, 20, 30];
export const HOUR_STEPS = [1, 2, 3, 4, 6, 8, 12];

/** Monday first, the order the editor shows them in. 0 is Sunday, as in cron. */
export const WEEK_ORDER = [1, 2, 3, 4, 5, 6, 0];
export const DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

const INT = /^\d+$/;

function intIn(value: string, min: number, max: number): number | null {
  if (!INT.test(value)) return null;
  const n = Number(value);
  return n >= min && n <= max ? n : null;
}

/** Day-of-week field such as "1", "1-5" or "1,3,5" (7 also means Sunday). */
function parseDays(field: string): number[] | null {
  const days = new Set<number>();
  for (const part of field.split(",")) {
    const range = part.match(/^(\d)-(\d)$/);
    if (range) {
      const from = intIn(range[1], 0, 7);
      const to = intIn(range[2], 0, 7);
      if (from === null || to === null || from > to) return null;
      for (let d = from; d <= to; d++) days.add(d % 7);
      continue;
    }
    const d = intIn(part, 0, 7);
    if (d === null) return null;
    days.add(d % 7);
  }
  return [...days].sort((a, b) => a - b);
}

function step(field: string, max: number): number | null {
  if (field === "*") return 1;
  const m = field.match(/^\*\/(\d+)$/);
  return m ? intIn(m[1], 1, max) : null;
}

export function parseCron(expr: string): Schedule {
  const cron = expr.trim().replace(/\s+/g, " ");
  const custom: Schedule = { kind: "custom", cron };
  const parts = cron.split(" ");
  if (parts.length !== 5) return custom;
  const [minuteF, hourF, dom, month, dow] = parts;
  if (dom !== "*" || month !== "*") return custom;

  if (hourF === "*" && dow === "*") {
    const every = step(minuteF, 59);
    if (every !== null) return { kind: "minutes", every };
  }
  const minute = intIn(minuteF, 0, 59);
  if (minute === null) return custom;
  if (dow === "*") {
    const every = step(hourF, 23);
    if (every !== null) return { kind: "hours", every, minute };
  }
  const hour = intIn(hourF, 0, 23);
  if (hour === null) return custom;
  if (dow === "*") return { kind: "daily", hour, minute };
  const days = parseDays(dow);
  if (days === null || days.length === 0) return custom;
  if (days.length === 7) return { kind: "daily", hour, minute };
  return { kind: "weekly", days, hour, minute };
}

export function toCron(schedule: Schedule): string {
  switch (schedule.kind) {
    case "minutes":
      return schedule.every === 1 ? "* * * * *" : `*/${schedule.every} * * * *`;
    case "hours":
      return `${schedule.minute} ${schedule.every === 1 ? "*" : `*/${schedule.every}`} * * *`;
    case "daily":
      return `${schedule.minute} ${schedule.hour} * * *`;
    case "weekly": {
      const days = [...new Set(schedule.days)].sort((a, b) => a - b);
      if (days.length === 7) return `${schedule.minute} ${schedule.hour} * * *`;
      return `${schedule.minute} ${schedule.hour} * * ${days.join(",")}`;
    }
    case "custom":
      return schedule.cron.trim().replace(/\s+/g, " ");
  }
}

const pad = (n: number) => String(n).padStart(2, "0");

export function formatUtcTime(hour: number, minute: number): string {
  return `${pad(hour)}:${pad(minute)} UTC`;
}

function listDays(days: number[]): string {
  const key = days.join(",");
  if (key === "1,2,3,4,5") return "weekday";
  if (key === "0,6") return "Saturday and Sunday";
  const names = WEEK_ORDER.filter((d) => days.includes(d)).map((d) => DAY_NAMES[d]);
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** A plain-English reading, e.g. "Every 5 minutes" or "Every Monday at 06:00 UTC". */
export function describeSchedule(schedule: Schedule): string {
  switch (schedule.kind) {
    case "minutes":
      return schedule.every === 1 ? "Every minute" : `Every ${schedule.every} minutes`;
    case "hours": {
      const past = schedule.minute === 0 ? "" : `, at ${pad(schedule.minute)} past`;
      return (schedule.every === 1 ? "Every hour" : `Every ${schedule.every} hours`) + past;
    }
    case "daily":
      return `Every day at ${formatUtcTime(schedule.hour, schedule.minute)}`;
    case "weekly":
      return `Every ${listDays(schedule.days)} at ${formatUtcTime(schedule.hour, schedule.minute)}`;
    case "custom":
      return `Custom schedule (${schedule.cron})`;
  }
}

export function describeCron(expr: string): string {
  return describeSchedule(parseCron(expr));
}

/** A sensible starting point when the user switches the editor to another kind. */
export function defaultFor(kind: ScheduleKind, from: Schedule): Schedule {
  const hour = "hour" in from ? from.hour : 6;
  const minute = "minute" in from ? from.minute : 0;
  switch (kind) {
    case "minutes":
      return { kind, every: 15 };
    case "hours":
      return { kind, every: 1, minute };
    case "daily":
      return { kind, hour, minute };
    case "weekly":
      return { kind, days: [1], hour, minute };
    case "custom":
      return { kind, cron: toCron(from) };
  }
}

/** "in 3 min", "in 2 h 5 min", "in 3 days" — for the next scheduled run. */
export function timeUntil(iso: string, now: number = Date.now()): string {
  const minutes = Math.max(0, Math.round((new Date(iso).getTime() - now) / 60_000));
  if (minutes < 1) return "in under a minute";
  if (minutes < 60) return `in ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return minutes % 60 === 0 ? `in ${hours} h` : `in ${hours} h ${minutes % 60} min`;
  return `in ${Math.round(hours / 24)} days`;
}

/** The viewer's local reading of a UTC time of day, e.g. "11:30 AM your time". */
export function localTimeHint(hour: number, minute: number, date: Date = new Date()): string {
  const d = new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate(), hour, minute));
  if (d.getTimezoneOffset() === 0) return "";
  const local = d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
  const dayShift = Math.round(
    (Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) -
      Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate())) /
      86_400_000,
  );
  const suffix = dayShift > 0 ? " the next day" : dayShift < 0 ? " the day before" : "";
  return `${local} your time${suffix}`;
}
