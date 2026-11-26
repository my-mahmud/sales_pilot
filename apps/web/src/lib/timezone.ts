/**
 * Wall-clock <-> UTC instant conversion for an arbitrary IANA timezone.
 *
 * Campaign scheduling is specified the way a person thinks about it — "start
 * at 2026-08-10 10:30:45, in the campaign's timezone" — but stored and
 * transmitted as a UTC instant. Those are different things the moment the
 * campaign's timezone isn't the viewer's browser timezone, which is the
 * normal case for a sales team scheduling into a prospect's region.
 *
 * Built on `Intl.DateTimeFormat` rather than a date library: the conversion
 * needed here is small and exact, and the project has no tz-aware date
 * dependency to reuse.
 */

const PARTS_FORMAT_OPTIONS: Intl.DateTimeFormatOptions = {
  hour12: false,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
};

/** The zone's UTC offset in milliseconds at a given instant (DST-aware). */
function offsetMsAt(utcMs: number, timeZone: string): number {
  const parts = new Intl.DateTimeFormat("en-US", { ...PARTS_FORMAT_OPTIONS, timeZone }).formatToParts(
    new Date(utcMs),
  );
  const read = (type: Intl.DateTimeFormatPartTypes): number =>
    Number(parts.find((part) => part.type === type)?.value ?? 0);
  const asIfUtc = Date.UTC(
    read("year"),
    read("month") - 1,
    read("day"),
    // Some locales render midnight as hour 24; normalize it back to 0.
    read("hour") % 24,
    read("minute"),
    read("second"),
  );
  return asIfUtc - utcMs;
}

export function isValidTimeZone(timeZone: string): boolean {
  if (!timeZone) return false;
  try {
    new Intl.DateTimeFormat("en-US", { timeZone });
    return true;
  } catch {
    return false;
  }
}

/**
 * Interpret `YYYY-MM-DD` + `HH:mm[:ss]` as wall-clock time in `timeZone` and
 * return the matching UTC instant as an ISO string.
 *
 * The offset is applied twice: the first pass uses the offset at the naive
 * instant, the second re-reads it at the corrected instant. That second pass
 * is what makes times near a DST transition land correctly, where the offset
 * before and after the shift differ.
 */
export function wallClockToUtcIso(date: string, time: string, timeZone: string): string {
  const normalizedTime = time.length === 5 ? `${time}:00` : time;
  const naiveMs = Date.parse(`${date}T${normalizedTime}Z`);
  if (Number.isNaN(naiveMs)) throw new Error("Invalid date or time.");
  const zone = isValidTimeZone(timeZone) ? timeZone : "UTC";

  let utcMs = naiveMs - offsetMsAt(naiveMs, zone);
  utcMs = naiveMs - offsetMsAt(utcMs, zone);
  return new Date(utcMs).toISOString();
}

/** The inverse: a UTC ISO instant as `{ date, time }` wall-clock in `timeZone`. */
export function utcIsoToWallClock(iso: string, timeZone: string): { date: string; time: string } {
  const utcMs = Date.parse(iso);
  if (Number.isNaN(utcMs)) return { date: "", time: "" };
  const zone = isValidTimeZone(timeZone) ? timeZone : "UTC";
  const local = new Date(utcMs + offsetMsAt(utcMs, zone));
  return {
    date: local.toISOString().slice(0, 10),
    time: local.toISOString().slice(11, 19),
  };
}

/** Human-readable rendering of a UTC instant in a specific zone, for display. */
export function formatInTimeZone(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return "—";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "—";
  const zone = isValidTimeZone(timeZone) ? timeZone : "UTC";
  return new Intl.DateTimeFormat(undefined, {
    timeZone: zone,
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(new Date(ms));
}

/** Clock time only (HH:MM:SS) — for dense activity tables. */
export function formatClockInTimeZone(iso: string | null | undefined, timeZone: string): string {
  if (!iso) return "—";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "—";
  const zone = isValidTimeZone(timeZone) ? timeZone : "UTC";
  return new Intl.DateTimeFormat(undefined, {
    timeZone: zone,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(new Date(ms));
}

/** The browser's own IANA zone, used as the default for a new campaign. */
export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** Enough zones to cover every commonly-sold-into region, used only when the
 * runtime predates `Intl.supportedValuesOf` — an empty picker would be worse
 * than a short one. */
const FALLBACK_TIME_ZONES = [
  "UTC",
  "America/Los_Angeles", "America/Denver", "America/Chicago", "America/New_York",
  "America/Toronto", "America/Mexico_City", "America/Bogota", "America/Sao_Paulo",
  "Europe/London", "Europe/Dublin", "Europe/Lisbon", "Europe/Madrid", "Europe/Paris",
  "Europe/Berlin", "Europe/Amsterdam", "Europe/Zurich", "Europe/Stockholm",
  "Europe/Warsaw", "Europe/Athens", "Europe/Istanbul", "Europe/Moscow",
  "Africa/Lagos", "Africa/Cairo", "Africa/Nairobi", "Africa/Johannesburg",
  "Asia/Dubai", "Asia/Karachi", "Asia/Kolkata", "Asia/Dhaka", "Asia/Bangkok",
  "Asia/Jakarta", "Asia/Singapore", "Asia/Hong_Kong", "Asia/Shanghai",
  "Asia/Tokyo", "Asia/Seoul", "Asia/Manila",
  "Australia/Perth", "Australia/Sydney", "Pacific/Auckland",
];

/** `-330` -> `"-05:30"`, for a picker label. */
function formatOffset(offsetMinutes: number): string {
  const sign = offsetMinutes < 0 ? "-" : "+";
  const abs = Math.abs(offsetMinutes);
  return `${sign}${String(Math.floor(abs / 60)).padStart(2, "0")}:${String(abs % 60).padStart(2, "0")}`;
}

export interface TimeZoneOption {
  value: string;
  label: string;
  offsetMinutes: number;
}

/**
 * Every IANA zone this runtime knows, labelled with its *current* UTC offset
 * and sorted west-to-east, for a timezone dropdown.
 *
 * The offset is only a label — the stored value is always the IANA name, so a
 * campaign scheduled in `Europe/Berlin` keeps following Berlin across DST
 * rather than being frozen at whatever offset was showing when it was picked.
 */
export function timeZoneOptions(): TimeZoneOption[] {
  const supported = (Intl as unknown as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf;
  let zones: string[];
  try {
    zones = supported ? supported("timeZone") : FALLBACK_TIME_ZONES;
  } catch {
    zones = FALLBACK_TIME_ZONES;
  }
  // `supportedValuesOf` omits "UTC" itself on some runtimes, and it is the
  // one value the API defaults to — it must always be selectable.
  if (!zones.includes("UTC")) zones = ["UTC", ...zones];

  const now = Date.now();
  return zones
    .map((zone) => {
      const offsetMinutes = Math.round(offsetMsAt(now, zone) / 60_000);
      return { value: zone, label: `(UTC${formatOffset(offsetMinutes)}) ${zone.replace(/_/g, " ")}`, offsetMinutes };
    })
    .sort((a, b) => a.offsetMinutes - b.offsetMinutes || a.value.localeCompare(b.value));
}

/** `9045` -> `"2h 30m 45s"`; `0` -> `"immediately"`. */
export function formatDuration(totalSeconds: number): string {
  if (!totalSeconds) return "immediately";
  const days = Math.floor(totalSeconds / 86_400);
  const hours = Math.floor((totalSeconds % 86_400) / 3_600);
  const minutes = Math.floor((totalSeconds % 3_600) / 60);
  const seconds = totalSeconds % 60;
  const parts: string[] = [];
  if (days) parts.push(`${days}d`);
  if (hours) parts.push(`${hours}h`);
  if (minutes) parts.push(`${minutes}m`);
  if (seconds) parts.push(`${seconds}s`);
  return parts.join(" ");
}
