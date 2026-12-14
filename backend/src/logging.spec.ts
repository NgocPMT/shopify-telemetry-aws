import { ConsoleLogger } from '@nestjs/common';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createAppLogger, isJsonLoggingEnabled } from './logging.js';

describe('isJsonLoggingEnabled', () => {
  it('returns true when LOG_FORMAT is json regardless of NODE_ENV', () => {
    expect(
      isJsonLoggingEnabled({ LOG_FORMAT: 'json', NODE_ENV: 'development' }),
    ).toBe(true);
    expect(isJsonLoggingEnabled({ LOG_FORMAT: ' JSON ' })).toBe(true);
  });

  it('returns false when LOG_FORMAT is text even in production', () => {
    expect(
      isJsonLoggingEnabled({ LOG_FORMAT: 'text', NODE_ENV: 'production' }),
    ).toBe(false);
  });

  it('defaults to true in production and false otherwise when LOG_FORMAT is unset', () => {
    expect(isJsonLoggingEnabled({ NODE_ENV: 'production' })).toBe(true);
    expect(isJsonLoggingEnabled({ NODE_ENV: 'development' })).toBe(false);
    expect(isJsonLoggingEnabled({ NODE_ENV: 'test' })).toBe(false);
    expect(isJsonLoggingEnabled({})).toBe(false);
  });
});

describe('createAppLogger', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  function captureStdout(): string[] {
    const chunks: string[] = [];
    vi.spyOn(process.stdout, 'write').mockImplementation(((
      chunk: string | Uint8Array,
    ) => {
      chunks.push(
        typeof chunk === 'string' ? chunk : Buffer.from(chunk).toString('utf8'),
      );
      return true;
    }) as typeof process.stdout.write);
    return chunks;
  }

  it('outputs valid single-line JSON when JSON logging is enabled', () => {
    const chunks = captureStdout();

    const logger = createAppLogger({ LOG_FORMAT: 'json' });
    expect(logger).toBeInstanceOf(ConsoleLogger);

    logger.log('Server started', 'Bootstrap');

    expect(chunks.length).toBeGreaterThan(0);
    const line = chunks.join('').trim();
    const parsed = JSON.parse(line) as Record<string, unknown>;
    expect(parsed.level).toBe('log');
    expect(parsed.message).toBe('Server started');
    expect(parsed.context).toBe('Bootstrap');
  });

  it('redacts sensitive fields in JSON logs', () => {
    const chunks = captureStdout();

    const logger = createAppLogger({ LOG_FORMAT: 'json' });
    logger.log({
      event: 'auth_check',
      password: 'secret-password',
      authorization: 'Bearer abc',
      clientSecret: 'shopify-secret',
      syncSecret: 'sync-123',
      'x-sync-secret': 'hdr-123',
      databaseUrl: 'postgres://user:pass@host/db',
    });

    const parsed = JSON.parse(chunks.join('').trim()) as {
      message: Record<string, unknown>;
    };
    expect(parsed.message.event).toBe('auth_check');
    expect(parsed.message.password).not.toBe('secret-password');
    expect(parsed.message.authorization).not.toBe('Bearer abc');
    expect(parsed.message.clientSecret).not.toBe('shopify-secret');
    expect(parsed.message.syncSecret).not.toBe('sync-123');
    expect(parsed.message['x-sync-secret']).not.toBe('hdr-123');
    expect(parsed.message.databaseUrl).not.toBe('postgres://user:pass@host/db');
  });
});
