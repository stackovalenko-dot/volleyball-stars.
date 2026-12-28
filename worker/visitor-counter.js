const ALLOWED_ORIGIN = "https://stackovalenko-dot.github.io";

function corsHeaders(origin) {
  return {
    "Access-Control-Allow-Origin": origin === ALLOWED_ORIGIN ? ALLOWED_ORIGIN : "null",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Vary": "Origin"
  };
}

async function verifyTelegramInitData(initData, botToken) {
  if (!initData || !botToken) return null;
  const params = new URLSearchParams(initData);
  const hash = params.get("hash");
  const authDate = Number(params.get("auth_date"));
  if (!hash || !Number.isFinite(authDate)) return null;
  if (Math.abs(Date.now() / 1000 - authDate) > 86400) return null;

  params.delete("hash");
  const dataCheckString = [...params.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([key, value]) => key + "=" + value)
    .join("\n");

  const encoder = new TextEncoder();
  const secretKey = await crypto.subtle.importKey(
    "raw", encoder.encode("WebAppData"), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  const secret = await crypto.subtle.sign("HMAC", secretKey, encoder.encode(botToken));
  const validationKey = await crypto.subtle.importKey(
    "raw", secret, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  const calculated = new Uint8Array(await crypto.subtle.sign("HMAC", validationKey, encoder.encode(dataCheckString)));
  const calculatedHex = [...calculated].map(b => b.toString(16).padStart(2, "0")).join("");
  if (calculatedHex.length !== hash.length) return null;
  let diff = 0;
  for (let i = 0; i < hash.length; i++) diff |= calculatedHex.charCodeAt(i) ^ hash.charCodeAt(i);
  if (diff !== 0) return null;

  try {
    const user = JSON.parse(params.get("user") || "null");
    return user && user.id ? String(user.id) : null;
  } catch {
    return null;
  }
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";
    const headers = corsHeaders(origin);

    if (request.method === "OPTIONS") {
      return new Response(null, { headers });
    }
    if (origin !== ALLOWED_ORIGIN) {
      return Response.json({ error: "Origin not allowed" }, { status: 403, headers });
    }
    if (request.method !== "POST") {
      return Response.json({ error: "Use POST" }, { status: 405, headers });
    }
    if (!env.VISITORS || !env.TELEGRAM_BOT_TOKEN) {
      return Response.json({ error: "Worker is not configured" }, { status: 503, headers });
    }

    try {
      const body = await request.json();
      const userId = await verifyTelegramInitData(body.initData, env.TELEGRAM_BOT_TOKEN);
      if (!userId) {
        return Response.json({ error: "Invalid Telegram session" }, { status: 401, headers });
      }

      const key = "user:" + userId;
      const existing = await env.VISITORS.get(key);
      if (!existing) {
        await env.VISITORS.put(key, String(Date.now()));
      }

      let total = 0;
      let cursor;
      do {
        const page = await env.VISITORS.list({ prefix: "user:", cursor, limit: 1000 });
        total += page.keys.length;
        cursor = page.list_complete ? undefined : page.cursor;
      } while (cursor);

      return Response.json({ total, counted: !existing }, { headers });
    } catch {
      return Response.json({ error: "Counter temporarily unavailable" }, { status: 500, headers });
    }
  }
};