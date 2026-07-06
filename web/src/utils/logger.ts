/**
 * Centralized Logging — Browser-compatible TypeScript
 *
 * Usage:
 *   import { logger, logExternalCall } from '@/utils/logger';
 *   logger.info('Component mounted', { component: 'ChatPanel' });
 *
 * In development: outputs to browser console at DEBUG+.
 * In production: outputs at INFO+ only.
 * Structured JSON mode available via import.meta.env.VITE_STRUCTURED_LOGGING.
 */

type LogLevel = "DEBUG" | "INFO" | "WARNING" | "ERROR" | "CRITICAL";

const LOG_LEVELS: Record<LogLevel, number> = {
  DEBUG: 10,
  INFO: 20,
  WARNING: 30,
  ERROR: 40,
  CRITICAL: 50,
};

const IS_DEV = import.meta.env.DEV;
const MIN_LEVEL: LogLevel = IS_DEV ? "DEBUG" : "INFO";
const STRUCTURED = import.meta.env.VITE_STRUCTURED_LOGGING === "true";

function formatMessage(
  level: LogLevel,
  message: string,
  data?: Record<string, unknown>,
): string {
  const ts = new Date().toISOString();
  if (STRUCTURED) {
    return JSON.stringify({ timestamp: ts, level, message, ...data });
  }
  const dataStr = data ? ` | ${JSON.stringify(data)}` : "";
  return `${ts} | frontend | ${level} | ${message}${dataStr}`;
}

function log(
  level: LogLevel,
  message: string,
  data?: Record<string, unknown>,
): void {
  if (LOG_LEVELS[level] < LOG_LEVELS[MIN_LEVEL]) return;

  const formatted = formatMessage(level, message, data);

  /* eslint-disable no-console -- logger is the ONLY place console calls are allowed */
  if (LOG_LEVELS[level] >= LOG_LEVELS.ERROR) {
    console.error(formatted);
  } else if (LOG_LEVELS[level] >= LOG_LEVELS.WARNING) {
    console.warn(formatted);
  } else if (LOG_LEVELS[level] >= LOG_LEVELS.INFO) {
    console.info(formatted);
  } else {
    console.debug(formatted);
  }
  /* eslint-enable no-console */
}

export const logger = {
  debug: (msg: string, data?: Record<string, unknown>) =>
    log("DEBUG", msg, data),
  info: (msg: string, data?: Record<string, unknown>) => log("INFO", msg, data),
  warning: (msg: string, data?: Record<string, unknown>) =>
    log("WARNING", msg, data),
  error: (msg: string, data?: Record<string, unknown>) =>
    log("ERROR", msg, data),
  critical: (msg: string, data?: Record<string, unknown>) =>
    log("CRITICAL", msg, data),
};

/** Log an external HTTP call with timing. */
export function logExternalCall(
  url: string,
  method: string,
  statusCode: number,
  elapsedMs: number,
  extra?: Record<string, unknown>,
): void {
  const level: LogLevel =
    statusCode >= 200 && statusCode < 400 ? "INFO" : "ERROR";
  log(
    level,
    `HTTP ${method.toUpperCase()} ${url} → ${statusCode} (${elapsedMs.toFixed(1)}ms)`,
    extra,
  );
}
