const ALLOWED_ORIGINS = new Set([
  "https://stackovalenko-dot.github.io"
]);

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    const corsOrigin = ALLOWED_ORIGINS.has(origin) ? origin : "";

    const headers = {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Vary": "Origin",
      ...(corsOrigin ? {
        "Access-Control-Allow-Origin": corsOrigin,
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type"
      } : {})
    };

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers });
    }

    if (origin && !corsOrigin) {
      return new Response(JSON.stringify({ error: "Origin not allowed" }), {
        status: 403, headers
      });
    }

    if (url.pathname === "/stats" && request.method === "GET") {
      const visitors = Number(await env.VISITORS.get("total") || 0);
      return new Response(JSON.stringify({ visitors }), { headers });
    }

    if (url.pathname === "/visit" && request.method === "POST") {
      if (!env.TELEGRAM_BOT_TOKEN) {
        return new Response(JSON.stringify({ error: "Missing bot token secret" }), {
          status: 500, headers
        });
      }

      let body;
      try {
        body = await request.json();
      } catch {
        return new Response(JSON.stringify({ error: "Invalid JSON" }), {
          status: 400, headers
        });
      }

      const verified = await verifyTelegramInitData(body?.initData, env.TELEGRAM_BOT_TOKEN);
      if (!verified.ok) {
        return new Response(JSON.stringify({ error: verified.error }), {
          status: 401, headers
        });
      }

      const visitorKey = "visitor:" + verified.userId;
      const seen = await env.VISITORS.get(visitorKey);
      let visitors = Number(await env.VISITORS.get("total") || 0);
      let counted = false;

      if (!seen) {
        await env.VISITORS.put(visitorKey, "1");
        visitors += 1;
        await env.VISITORS.put("total", String(visitors));
        counted = true;
      }

      return new Response(JSON.stringify({ counted, visitors }), { headers });
    }

    if (url.pathname === "/" && request.method === "GET") {
      return new Response(JSON.stringify({ status: "ok" }), { headers });
    }

    return new Response(JSON.stringify({ error: "Not found" }), {
      status: 404, headers
    });
  }
};

async function verifyTelegramInitData(initData, botToken) {
  if (typeof initData !== "string" || !initData) {
    return { ok: false, error: "Missing Telegram initData" };
  }

  const params = new URLSearchParams(initData);
  const receivedHash = params.get("hash");
  const authDate = Number(params.get("auth_date"));
  const userRaw = params.get("user");

  if (!receivedHash || !/^[a-f0-9]{64}$/i.test(receivedHash) ||
      !Number.isFinite(authDate) || !userRaw) {
    return { ok: false, error: "Invalid Telegram initData" };
  }

  const now = Math.floor(Date.now() / 1000);
  if (authDate > now + 60 || now - authDate > 86400) {
    return { ok: false, error: "Expired Telegram initData" };
  }

  params.delete("hash");
  params.delete("signature");
  const dataCheckString = [...params.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, value]) => key + "=" + value)
    .join("\n");

  const encoder = new TextEncoder();
  const secretKey = await crypto.subtle.importKey(
    "raw", encoder.encode("WebAppData"),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  const secret = await crypto.subtle.sign(
    "HMAC", secretKey, encoder.encode(botToken)
  );
  const validationKey = await crypto.subtle.importKey(
    "raw", secret, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  const calculated = new Uint8Array(await crypto.subtle.sign(
    "HMAC", validationKey, encoder.encode(dataCheckString)
  ));
  const calculatedHash = [...calculated]
    .map(byte => byte.toString(16).padStart(2, "0")).join("");

  if (!constantTimeEqual(calculatedHash, receivedHash.toLowerCase())) {
    return { ok: false, error: "Telegram signature check failed" };
  }

  try {
    const user = JSON.parse(userRaw);
    if (!user || user.id === undefined || user.id === null) {
      return { ok: false, error: "Telegram user ID missing" };
    }
    return { ok: true, userId: String(user.id) };
  } catch {
    return { ok: false, error: "Invalid Telegram user data" };
  }
}

function constantTimeEqual(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}
