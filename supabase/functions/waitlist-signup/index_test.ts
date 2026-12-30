import { createWaitlistSignupHandler } from "./index.ts";

const ENV = {
  ALLOWED_ORIGINS: "https://brochure.example",
  SUPABASE_URL: "https://supabase.example",
  SUPABASE_SERVICE_ROLE_KEY: "local-service-role-key",
  TURNSTILE_SECRET_KEY: "local-turnstile-secret",
  RATE_LIMIT_PEPPER: "local-rate-limit-pepper",
  BROCHURE_BASE_URL: "https://brochure.example",
  MAIL_MODE: "log",
};

const makeHandler = (
  fetcher: typeof fetch = fetch,
  overrides: Record<string, string | undefined> = {},
  log: (...values: unknown[]) => void = () => {},
) =>
  createWaitlistSignupHandler({
    env: (name) => overrides[name] ?? ENV[name as keyof typeof ENV],
    fetcher,
    now: () => new Date("2026-03-04T04:05:06.000Z"),
    log,
  });

Deno.test("preflight echoes an exactly allowed origin", async () => {
  const response = await makeHandler()(
    new Request("https://supabase.example/functions/v1/waitlist-signup", {
      method: "OPTIONS",
      headers: { origin: "https://brochure.example" },
    }),
  );

  assertEquals(response.status, 204);
  assertEquals(
    response.headers.get("access-control-allow-origin"),
    "https://brochure.example",
  );
  assertEquals(response.headers.get("access-control-allow-methods"), "POST, OPTIONS");
});

Deno.test("a filled honeypot returns success without outbound side effects", async () => {
  let outboundCalls = 0;
  const handler = makeHandler(async () => {
    outboundCalls += 1;
    throw new Error("honeypot must not call any upstream service");
  });

  const response = await handler(
    new Request("https://supabase.example/functions/v1/waitlist-signup", {
      method: "POST",
      headers: {
        origin: "https://brochure.example",
        "content-type": "application/json",
      },
      body: JSON.stringify({ honeypot: "bot-filled" }),
    }),
  );

  assertEquals(response.status, 200);
  assertEquals(await response.json(), { status: "ok" });
  assertEquals(outboundCalls, 0);
});

Deno.test("valid signup stores a token hash and logs its link in local mode", async () => {
  const mock = makeUpstream({
    signupStatus: "pending_created",
  });
  const logged: unknown[][] = [];
  const handler = makeHandler(mock.fetcher, {}, (...values) => logged.push(values));

  const response = await handler(signupRequest({
    email: "Alice@Example.com",
    first_name: "Alice",
    privacy_version: "2026-03-01",
    turnstile_token: "valid-turnstile-token",
  }));

  assertEquals(response.status, 200);
  assertEquals(await response.text(), '{"status":"ok"}');
  assertEquals(
    mock.calls.map((call) => call.url),
    [
      "https://supabase.example/rest/v1/rpc/check_and_increment_waiting_list_rate_limit",
      "https://challenges.cloudflare.com/turnstile/v0/siteverify",
      "https://supabase.example/rest/v1/rpc/signup_waiting_list_entry",
      "https://supabase.example/rest/v1/rpc/check_and_increment_waiting_list_rate_limit",
    ],
  );

  const ipBudget = requestBody(mock.calls[0]);
  const signup = requestBody(mock.calls[2]);
  const emailBudget = requestBody(mock.calls[3]);
  assertEquals(ipBudget.p_kind, "ip");
  assertEquals(ipBudget.p_limit, 5);
  assertEquals(ipBudget.p_window_start, "2026-03-04T04:00:00.000Z");
  assertEquals(
    ipBudget.p_subject_hash,
    "051be2426ef92b0aa193fe59e5de14d7ab85e126cdcaea1a4b7446df60d8d7de",
  );
  assertEquals(signup.p_email, "Alice@Example.com");
  assertEquals(signup.p_first_name, "Alice");
  assertEquals(signup.p_privacy_version, "2026-03-01");
  assertEquals(/^[0-9a-f]{64}$/.test(String(signup.p_confirmation_token_hash)), true);
  assertEquals(emailBudget.p_kind, "email");
  assertEquals(emailBudget.p_limit, 3);
  assertEquals(emailBudget.p_window_start, "2026-03-04T00:00:00.000Z");
  assertEquals(
    emailBudget.p_subject_hash,
    "450a9a0bf9b299e1f68018ab62160c64618d09e0233fdbb22103afc41e61be08",
  );

  assertEquals(logged.length, 1);
  const link = String(logged[0][0]);
  const token = new URL(link).searchParams.get("token");
  assertEquals(token !== null && token.length > 0, true);
  assertEquals(link.includes("/waitlist/confirm?token="), true);
  assertEquals(await sha256HexForTest(token!), signup.p_confirmation_token_hash);
});

Deno.test("the sixth IP attempt is denied before Turnstile or signup", async () => {
  const mock = makeUpstream({ ipAllowed: false });
  const response = await makeHandler(mock.fetcher)(signupRequest({
    email: "alice@example.com",
    privacy_version: "2026-03-01",
    turnstile_token: "valid-turnstile-token",
  }));

  assertEquals(response.status, 429);
  assertEquals(mock.calls.length, 1);
});

Deno.test("a missing token consumes the IP budget and returns a generic 400", async () => {
  const mock = makeUpstream();
  const response = await makeHandler(mock.fetcher)(signupRequest({
    email: "alice@example.com",
    privacy_version: "2026-03-01",
  }));

  assertEquals(response.status, 400);
  assertEquals(await response.text(), '{"status":"error"}');
  assertEquals(mock.calls.length, 1);
});

Deno.test("Turnstile failure returns 403 after consuming the IP budget", async () => {
  const mock = makeUpstream({ turnstileSuccess: false });
  const response = await makeHandler(mock.fetcher)(signupRequest({
    email: "alice@example.com",
    privacy_version: "2026-03-01",
    turnstile_token: "invalid-token",
  }));

  assertEquals(response.status, 403);
  assertEquals(mock.calls.length, 2);
});

Deno.test("already-confirmed signups return success without an email budget or mail", async () => {
  const mock = makeUpstream({ signupStatus: "already_confirmed" });
  const response = await makeHandler(
    mock.fetcher,
    { MAIL_MODE: "resend" },
  )(signupRequest({
    email: "alice@example.com",
    privacy_version: "2026-03-01",
    turnstile_token: "valid-turnstile-token",
  }));

  assertEquals(response.status, 200);
  assertEquals(await response.text(), '{"status":"ok"}');
  assertEquals(
    mock.calls.filter((call) =>
      call.url.endsWith("check_and_increment_waiting_list_rate_limit")
    ).length,
    1,
  );
  assertEquals(mock.calls.some((call) => call.url === "https://api.resend.com/emails"), false);
});

Deno.test("an exhausted email budget silently suppresses mail with the same success", async () => {
  const mock = makeUpstream({ emailAllowed: false });
  const response = await makeHandler(
    mock.fetcher,
    { MAIL_MODE: "resend" },
  )(signupRequest({
    email: "alice@example.com",
    privacy_version: "2026-03-01",
    turnstile_token: "valid-turnstile-token",
  }));

  assertEquals(response.status, 200);
  assertEquals(await response.text(), '{"status":"ok"}');
  assertEquals(mock.calls.some((call) => call.url === "https://api.resend.com/emails"), false);
});

Deno.test("a Resend failure returns a generic retryable 502", async () => {
  const mock = makeUpstream({ resendStatus: 503 });
  const response = await makeHandler(
    mock.fetcher,
    {
      MAIL_MODE: "resend",
      RESEND_API_KEY: "local-resend-key",
      RESEND_FROM: "Memo Tables <waitlist@example.com>",
    },
  )(signupRequest({
    email: "alice@example.com",
    privacy_version: "2026-03-01",
    turnstile_token: "valid-turnstile-token",
  }));

  assertEquals(response.status, 502);
  assertEquals(await response.text(), '{"status":"error"}');
});

Deno.test("the signup RPC validation code maps to a generic 400", async () => {
  const mock = makeUpstream({ signupFailureCode: "22023" });
  const response = await makeHandler(mock.fetcher)(signupRequest({
    email: "not-an-email",
    privacy_version: "2026-03-01",
    turnstile_token: "valid-turnstile-token",
  }));

  assertEquals(response.status, 400);
  assertEquals(await response.text(), '{"status":"error"}');
});

Deno.test("a disallowed origin is rejected before the request body or upstreams", async () => {
  let outboundCalls = 0;
  const handler = makeHandler(
    async () => {
      outboundCalls += 1;
      throw new Error("disallowed origin must not call an upstream");
    },
  );
  const response = await handler(
    new Request("https://supabase.example/functions/v1/waitlist-signup", {
      method: "POST",
      headers: {
        origin: "https://attacker.example",
        "content-type": "application/json",
      },
      body: JSON.stringify({ honeypot: "trap" }),
    }),
  );

  assertEquals(response.status, 403);
  assertEquals(response.headers.has("access-control-allow-origin"), false);
  assertEquals(outboundCalls, 0);
});

Deno.test("Resend receives the raw confirmation link and service-side credentials", async () => {
  const mock = makeUpstream();
  const response = await makeHandler(
    mock.fetcher,
    {
      MAIL_MODE: "resend",
      RESEND_API_KEY: "local-resend-key",
      RESEND_FROM: "Memo Tables <waitlist@example.com>",
    },
  )(signupRequest({
    email: "alice@example.com",
    first_name: "Alice",
    privacy_version: "2026-03-01",
    turnstile_token: "valid-turnstile-token",
  }));

  assertEquals(response.status, 200);
  const mailCall = mock.calls.find((call) => call.url === "https://api.resend.com/emails");
  if (!mailCall) throw new Error("Expected a Resend call");
  assertEquals(new Headers(mailCall.init?.headers).get("authorization"), "Bearer local-resend-key");
  const mail = JSON.parse(String(mailCall.init?.body));
  assertEquals(mail.from, "Memo Tables <waitlist@example.com>");
  assertEquals(mail.to, ["alice@example.com"]);
  assertEquals(mail.subject, "Confirm your Memo Tables waitlist signup");
  assertEquals(mail.text.includes("https://brochure.example/waitlist/confirm?token="), true);
});

function assertEquals(actual: unknown, expected: unknown) {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(
      `Expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`,
    );
  }
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function makeUpstream(options: {
  ipAllowed?: boolean;
  emailAllowed?: boolean;
  signupStatus?: string;
  signupFailureCode?: string;
  turnstileSuccess?: boolean;
  resendStatus?: number;
} = {}) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fetcher: typeof fetch = async (input, init) => {
    const url = String(input);
    calls.push({ url, init });
    if (url === "https://challenges.cloudflare.com/turnstile/v0/siteverify") {
      return jsonResponse({ success: options.turnstileSuccess ?? true });
    }
    if (url.endsWith("/check_and_increment_waiting_list_rate_limit")) {
      const body = JSON.parse(String(init?.body));
      const allowed = body.p_kind === "ip"
        ? options.ipAllowed ?? true
        : options.emailAllowed ?? true;
      return jsonResponse([{ allowed, current_count: allowed ? 1 : 6 }]);
    }
    if (url.endsWith("/signup_waiting_list_entry")) {
      if (options.signupFailureCode) {
        return jsonResponse({ code: options.signupFailureCode }, 400);
      }
      return jsonResponse([{ status: options.signupStatus ?? "pending_created" }]);
    }
    if (url === "https://api.resend.com/emails") {
      return jsonResponse({}, options.resendStatus ?? 200);
    }
    throw new Error(`Unexpected outbound request: ${url}`);
  };
  return { calls, fetcher };
}

function signupRequest(body: Record<string, unknown>): Request {
  return new Request("https://supabase.example/functions/v1/waitlist-signup", {
    method: "POST",
    headers: {
      origin: "https://brochure.example",
      "content-type": "application/json",
      "x-forwarded-for": "203.0.113.8, 198.51.100.1",
    },
    body: JSON.stringify(body),
  });
}

function requestBody(call: { init?: RequestInit }): Record<string, unknown> {
  return JSON.parse(String(call.init?.body));
}

async function sha256HexForTest(value: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(value),
  );
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("");
}
