const DEFAULT_ALLOWED_ORIGINS = ["http://localhost:5173"];
const TURNSTILE_VERIFY_URL =
  "https://challenges.cloudflare.com/turnstile/v0/siteverify";
const RESEND_EMAILS_URL = "https://api.resend.com/emails";
const GENERIC_BODY = JSON.stringify({ status: "error" });
const SUCCESS_BODY = JSON.stringify({ status: "ok" });

type Environment = (name: string) => string | undefined;

export interface WaitlistSignupDependencies {
  env?: Environment;
  fetcher?: typeof fetch;
  now?: () => Date;
  log?: (...values: unknown[]) => void;
}

class RpcError extends Error {
  readonly code?: string;

  constructor(code?: string) {
    super("PostgREST RPC failed");
    this.code = code;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function allowedOrigins(env: Environment): string[] {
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

function responseHeaders(origin?: string, preflight = false): Headers {
  const headers = new Headers({
    "Cache-Control": "no-store",
    "Vary": "Origin",
  });
  if (origin) headers.set("Access-Control-Allow-Origin", origin);
  if (preflight) {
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
  body = GENERIC_BODY,
  origin?: string,
): Response {
  return new Response(body, {
    status,
    headers: responseHeaders(origin),
  });
}

function requiredEnv(env: Environment, name: string): string {
  const value = env(name);
  if (value === undefined || value.length === 0) {
    throw new Error(`Missing required environment variable: ${name}`);
  }
  return value;
}

function toHex(bytes: Uint8Array): string {
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function hmacHex(value: string, pepper: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(pepper),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const signature = await crypto.subtle.sign(
    "HMAC",
    key,
    new TextEncoder().encode(value),
  );
  return toHex(new Uint8Array(signature));
}

async function sha256Hex(value: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(value),
  );
  return toHex(new Uint8Array(digest));
}

function encodeBase64Url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function windowStart(now: Date, kind: "hour" | "day"): string {
  const start = new Date(now.getTime());
  if (kind === "hour") {
    start.setUTCMinutes(0, 0, 0);
  } else {
    start.setUTCHours(0, 0, 0, 0);
  }
  return start.toISOString();
}

function getClientIp(request: Request): string {
  const forwardedFor = request.headers.get("x-forwarded-for");
  const firstHop = forwardedFor?.split(",", 1)[0]?.trim();
  return firstHop || request.headers.get("x-real-ip")?.trim() || "";
}

async function callRpc(
  fetcher: typeof fetch,
  env: Environment,
  functionName: string,
  parameters: Record<string, unknown>,
): Promise<unknown> {
  const supabaseUrl = requiredEnv(env, "SUPABASE_URL").replace(/\/+$/, "");
  const serviceRoleKey = requiredEnv(env, "SUPABASE_SERVICE_ROLE_KEY");
  const response = await fetcher(
    `${supabaseUrl}/rest/v1/rpc/${functionName}`,
    {
      method: "POST",
      headers: {
        "apikey": serviceRoleKey,
        "Authorization": `Bearer ${serviceRoleKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(parameters),
    },
  );

  let result: unknown;
  try {
    result = await response.json();
  } catch {
    result = null;
  }
  if (!response.ok) {
    const code = isRecord(result) && typeof result.code === "string"
      ? result.code
      : undefined;
    throw new RpcError(code);
  }
  return result;
}

function firstRpcRow(result: unknown): Record<string, unknown> | null {
  if (Array.isArray(result)) return isRecord(result[0]) ? result[0] : null;
  return isRecord(result) ? result : null;
}

async function consumeRateLimit(
  fetcher: typeof fetch,
  env: Environment,
  subject: string,
  kind: "ip" | "email",
  limit: number,
  rateLimitWindowStart: string,
): Promise<boolean> {
  const result = await callRpc(
    fetcher,
    env,
    "check_and_increment_waiting_list_rate_limit",
    {
      p_subject_hash: await hmacHex(subject, requiredEnv(env, "RATE_LIMIT_PEPPER")),
      p_kind: kind,
      p_limit: limit,
      p_window_start: rateLimitWindowStart,
    },
  );
  const row = firstRpcRow(result);
  if (!row || typeof row.allowed !== "boolean") {
    throw new Error("Invalid rate limit RPC response");
  }
  return row.allowed;
}

async function verifyTurnstile(
  fetcher: typeof fetch,
  secret: string,
  token: string,
): Promise<boolean> {
  try {
    const response = await fetcher(TURNSTILE_VERIFY_URL, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ secret, response: token }),
    });
    if (!response.ok) return false;
    const result: unknown = await response.json();
    return isRecord(result) && result.success === true;
  } catch {
    return false;
  }
}

function isFilledHoneypot(honeypotValue: unknown): boolean {
  return honeypotValue !== undefined && honeypotValue !== null &&
    honeypotValue !== false && honeypotValue !== 0 && honeypotValue !== "";
}

function makeConfirmationLink(env: Environment, token: string): string {
  const configuredBase = requiredEnv(env, "BROCHURE_BASE_URL").replace(/\/+$/, "");
  const base = new URL(configuredBase);
  if (
    (base.protocol !== "http:" && base.protocol !== "https:") ||
    base.search.length > 0 || base.hash.length > 0
  ) {
    throw new Error("Invalid BROCHURE_BASE_URL");
  }
  return `${configuredBase}/waitlist/confirm?token=${token}`;
}

async function sendConfirmationEmail(
  fetcher: typeof fetch,
  env: Environment,
  log: (...values: unknown[]) => void,
  email: string,
  firstName: string | null,
  link: string,
): Promise<boolean> {
  const mode = env("MAIL_MODE") ?? "log";
  if (mode === "log") {
    log(link);
    return true;
  }
  if (mode !== "resend") return false;

  const apiKey = requiredEnv(env, "RESEND_API_KEY");
  const from = requiredEnv(env, "RESEND_FROM");
  const greeting = firstName ? `Hi ${firstName},` : "Hello,";
  const text = [
    greeting,
    "",
    "Thanks for joining the Memo Tables waitlist.",
    "Confirm your email address using this link:",
    link,
    "",
    "If you did not request this, you can ignore this email.",
  ].join("\n");

  const response = await fetcher(RESEND_EMAILS_URL, {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${apiKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      from,
      to: [email],
      subject: "Confirm your Memo Tables waitlist signup",
      text,
    }),
  });
  return response.ok;
}

export function createWaitlistSignupHandler(
  dependencies: WaitlistSignupDependencies = {},
): (request: Request) => Promise<Response> {
  const env = dependencies.env ?? ((name: string) => Deno.env.get(name));
  const fetcher = dependencies.fetcher ?? globalThis.fetch.bind(globalThis);
  const now = dependencies.now ?? (() => new Date());
  const log = dependencies.log ?? ((...values: unknown[]) => console.log(...values));

  return async (request: Request): Promise<Response> => {
    const origin = request.headers.get("origin") ?? undefined;
    const isAllowedOrigin = origin !== undefined &&
      allowedOrigins(env).includes(origin);

    if (origin !== undefined && !isAllowedOrigin) {
      return jsonResponse(403);
    }

    if (request.method === "OPTIONS") {
      if (!isAllowedOrigin || origin === undefined) return jsonResponse(403);
      return new Response(null, {
        status: 204,
        headers: responseHeaders(origin, true),
      });
    }

    const corsOrigin = isAllowedOrigin ? origin : undefined;
    if (request.method !== "POST") return jsonResponse(405, GENERIC_BODY, corsOrigin);

    let payload: unknown = null;
    let invalidJson = false;
    try {
      payload = await request.json();
    } catch {
      invalidJson = true;
    }

    const body = isRecord(payload) ? payload : null;
    if (body && isFilledHoneypot(body.honeypot)) {
      return jsonResponse(200, SUCCESS_BODY, corsOrigin);
    }

    let ipAllowed: boolean;
    try {
      ipAllowed = await consumeRateLimit(
        fetcher,
        env,
        getClientIp(request),
        "ip",
        5,
        windowStart(now(), "hour"),
      );
    } catch {
      return jsonResponse(502, GENERIC_BODY, corsOrigin);
    }
    if (!ipAllowed) return jsonResponse(429, GENERIC_BODY, corsOrigin);

    if (invalidJson || !body) return jsonResponse(400, GENERIC_BODY, corsOrigin);
    const token = body.turnstile_token;
    if (typeof token !== "string" || token.length === 0) {
      return jsonResponse(400, GENERIC_BODY, corsOrigin);
    }

    const email = body.email;
    const privacyVersion = body.privacy_version;
    const firstName = body.first_name;
    if (
      typeof email !== "string" ||
      typeof privacyVersion !== "string" ||
      (firstName !== undefined && firstName !== null &&
        typeof firstName !== "string")
    ) {
      return jsonResponse(400, GENERIC_BODY, corsOrigin);
    }

    let turnstileSecret: string;
    try {
      turnstileSecret = requiredEnv(env, "TURNSTILE_SECRET_KEY");
    } catch {
      return jsonResponse(403, GENERIC_BODY, corsOrigin);
    }
    if (!await verifyTurnstile(fetcher, turnstileSecret, token)) {
      return jsonResponse(403, GENERIC_BODY, corsOrigin);
    }

    let rawToken: string;
    let tokenHash: string;
    try {
      rawToken = encodeBase64Url(crypto.getRandomValues(new Uint8Array(32)));
      tokenHash = await sha256Hex(rawToken);
    } catch {
      return jsonResponse(502, GENERIC_BODY, corsOrigin);
    }

    let signupResult: unknown;
    try {
      signupResult = await callRpc(fetcher, env, "signup_waiting_list_entry", {
        p_email: email,
        p_first_name: firstName ?? null,
        p_privacy_version: privacyVersion,
        p_confirmation_token_hash: tokenHash,
      });
    } catch (error) {
      return jsonResponse(
        error instanceof RpcError && error.code === "22023" ? 400 : 502,
        GENERIC_BODY,
        corsOrigin,
      );
    }

    const signup = firstRpcRow(signupResult);
    const signupStatus = signup?.status;
    if (signupStatus === "already_confirmed") {
      return jsonResponse(200, SUCCESS_BODY, corsOrigin);
    }
    if (
      signupStatus !== "pending_created" &&
      signupStatus !== "pending_resent" &&
      signupStatus !== "resubscribe_pending"
    ) {
      return jsonResponse(502, GENERIC_BODY, corsOrigin);
    }

    let emailAllowed: boolean;
    try {
      emailAllowed = await consumeRateLimit(
        fetcher,
        env,
        email.trim().toLowerCase(),
        "email",
        3,
        windowStart(now(), "day"),
      );
    } catch {
      return jsonResponse(502, GENERIC_BODY, corsOrigin);
    }
    if (!emailAllowed) return jsonResponse(200, SUCCESS_BODY, corsOrigin);

    let link: string;
    try {
      link = makeConfirmationLink(env, rawToken);
      const emailSent = await sendConfirmationEmail(
        fetcher,
        env,
        log,
        email,
        typeof firstName === "string" ? firstName.trim() || null : null,
        link,
      );
      if (!emailSent) return jsonResponse(502, GENERIC_BODY, corsOrigin);
    } catch {
      return jsonResponse(502, GENERIC_BODY, corsOrigin);
    }
    return jsonResponse(200, SUCCESS_BODY, corsOrigin);
  };
}

if (import.meta.main) {
  Deno.serve(createWaitlistSignupHandler());
}
