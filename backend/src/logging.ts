import { ConsoleLogger } from '@nestjs/common';

const REDACTED_LOG_FIELDS = [
  'password',
  'authorization',
  'clientSecret',
  'syncSecret',
  'x-sync-secret',
  'databaseUrl',
];

/** Returns true when structured JSON logging should be enabled for the given env. */
export function isJsonLoggingEnabled(
  env: Record<string, string | undefined> = process.env,
): boolean {
  const explicitFormat = env.LOG_FORMAT?.trim().toLowerCase();
  if (explicitFormat === 'json') {
    return true;
  }
  if (explicitFormat === 'text') {
    return false;
  }
  return env.NODE_ENV?.trim().toLowerCase() === 'production';
}

/** Creates the NestJS application logger with optional JSON output and field redaction. */
export function createAppLogger(
  env: Record<string, string | undefined> = process.env,
): ConsoleLogger {
  return new ConsoleLogger({
    json: isJsonLoggingEnabled(env),
    redact: REDACTED_LOG_FIELDS,
  });
}
