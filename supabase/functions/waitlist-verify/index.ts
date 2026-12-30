const DEFAULT_ALLOWED_ORIGINS = ["http://localhost:5173"];
const INVALID_BODY = JSON.stringify({ status: "invalid_or_expired" });
const ERROR_BODY = JSON.stringify({ status: "error" });
const CONFIRMED_BODY = JSON.stringify({ status: "confirmed" });
const TOKEN_PATTERN = /^[A-Za-z0-9_-]{43}$/;

type EnvironmentReader = (name: string) => string | undefined;

export interface WaitlistVerifyDependencies {
  env?: EnvironmentReader;
  fetcher?: typeof fetch;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function allowedOrigins(env: EnvironmentReader): string[] {
  const configured = env("ALLOWED_ORIGINS");
  if (configured === undefined) return DEFAULT_ALLOWED_ORIGINS;
  return configured.split(",").map((origin) => origin.trim()).filter((origin) => {
    try {
      const parsed = new URL(origin);
      return (parsed.protocol === "http:" || parsed.protocol === "https:") &&
        parsed.origin === origin;
    } catch {
      return false;
    }
  });
}

function responseHeaders(origin?: string, isPreflight = false): Headers {
  const headers = new Headers({
    "Cache-Control": "no-store",
    "Vary": "Origin",
  });
  if (origin) headers.set("Access-Control-Allow-Origin", origin);
  if (isPreflight) {
    headers.set("Access-Control-Allow-Methods", "POST, OPTIONS");
    headers.set("Access-Control-Allow-Headers", "content-type");
    headers.set("Access-Control-Max-Age", "600");
  } else {
    headers.set("Content-Type", "application/json; charset=utf-8");
  }
  return headers;
}

function jsonResponse(
  status: number,
  body: string,
  origin?: string,
): Response {
  return new Response(body, {
    status,
    headers: responseHeaders(origin),
  });
}

function requiredEnv(env: EnvironmentReader, name: string): string {
  const value = env(name);
  if (value === undefined || value.length === 0) {
    throw new Error(`Missing required environment variable: ${name}`);
  }
  return value;
}

function toHex(bytes: Uint8Array): string {
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function sha256Hex(value: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(value),
  );
  return toHex(new Uint8Array(digest));
}

async function callConfirmRpc(
  fetcher: typeof fetch,
  env: EnvironmentReader,
  tokenHash: string,
): Promise<unknown> {
  const supabaseUrl = requiredEnv(env, "SUPABASE_URL").replace(/\/+$/, "");
  const serviceRoleKey = requiredEnv(env, "SUPABASE_SERVICE_ROLE_KEY");
  const response = await fetcher(
    `${supabaseUrl}/rest/v1/rpc/confirm_waiting_list_entry`,
    {
      method: "POST",
      headers: {
        "apikey": serviceRoleKey,
        "Authorization": `Bearer ${serviceRoleKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ p_confirmation_token_hash: tokenHash }),
    },
  );

  let result: unknown;
  try {
    result = await response.json();
  } catch {
    result = null;
  }
  if (!response.ok) throw new Error("PostgREST RPC failed");
  return result;
}

function firstRpcRow(result: unknown): Record<string, unknown> | null {
  if (Array.isArray(result)) return isRecord(result[0]) ? result[0] : null;
  return isRecord(result) ? result : null;
}

export function createWaitlistVerifyHandler(
  dependencies: WaitlistVerifyDependencies = {},
): (request: Request) => Promise<Response> {
  const env = dependencies.env ?? ((name: string) => Deno.env.get(name));
  const fetcher = dependencies.fetcher ?? globalThis.fetch.bind(globalThis);

  return async (request: Request): Promise<Response> => {
    const origin = request.headers.get("origin") ?? undefined;
    const isAllowedOrigin = origin !== undefined &&
      allowedOrigins(env).includes(origin);

    if (origin !== undefined && !isAllowedOrigin) {
      return jsonResponse(403, ERROR_BODY);
    }

    if (request.method === "OPTIONS") {
      if (!isAllowedOrigin || origin === undefined) {
        return jsonResponse(403, ERROR_BODY);
      }
      return new Response(null, {
        status: 204,
        headers: responseHeaders(origin, true),
      });
    }

    const corsOrigin = isAllowedOrigin ? origin : undefined;
    if (request.method !== "POST") {
      return jsonResponse(405, ERROR_BODY, corsOrigin);
    }

    let payload: unknown;
    try {
      payload = await request.json();
    } catch {
      return jsonResponse(400, INVALID_BODY, corsOrigin);
    }

    const token = isRecord(payload) ? payload.token : undefined;
    if (typeof token !== "string" || !TOKEN_PATTERN.test(token)) {
      return jsonResponse(400, INVALID_BODY, corsOrigin);
    }

    try {
      const tokenHash = await sha256Hex(token);
      const result = await callConfirmRpc(fetcher, env, tokenHash);
      const status = firstRpcRow(result)?.status;
      if (status === "confirmed") {
        return jsonResponse(200, CONFIRMED_BODY, corsOrigin);
      }
      if (status === "invalid_or_expired") {
        return jsonResponse(400, INVALID_BODY, corsOrigin);
      }
    } catch {
      // Do not expose PostgREST errors or configuration details to callers.
    }

    return jsonResponse(502, ERROR_BODY, corsOrigin);
  };
}

if (import.meta.main) {
  Deno.serve(createWaitlistVerifyHandler());
}
