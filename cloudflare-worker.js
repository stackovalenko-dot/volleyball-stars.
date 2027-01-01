const ALLOWED_ORIGINS = new Set([
  "https://stackovalenko-dot.github.io"
]);

const GAMES = new Set([
  "volleyball-stars",
  "tetris",
  "checkers",
  "survival",
  "street-racer",
  "tic-tac-toe"
]);

function json(data, headers, status = 200) {
  return new Response(JSON.stringify(data), { status, headers });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const origin = request.headers.get("Origin") || "";
    const allowedOrigin = ALLOWED_ORIGINS.has(origin) ? origin : "";

    const headers = {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Vary": "Origin",
      ...(allowedOrigin ? {
        "Access-Control-Allow-Origin": allowedOrigin,
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type"
      } : {})
    };

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers });
    }

    if (origin && !allowedOrigin) {
      return json({ error: "Origin not allowed" }, headers, 403);
    }

    if (!env.VISITORS) {
      return json({ error: "KV binding VISITORS is missing" }, headers, 503);
    }

    try {
      if (url.pathname === "/stats" && request.method === "GET") {
        const visitors = Number(await env.VISITORS.get("total") || "0");
        return json({ visitors }, headers);
      }

      if (url.pathname === "/visit" && request.method === "POST") {
        const visitors = Number(await env.VISITORS.get("total") || "0") + 1;
        await env.VISITORS.put("total", String(visitors));
        return json({ visitors }, headers);
      }

      // Записує один запуск конкретної гри.
      if (url.pathname === "/game-launch" && request.method === "POST") {
        let body;
        try {
          body = await request.json();
        } catch {
          return json({ error: "Invalid JSON" }, headers, 400);
        }

        const game = String(body?.game || "");
        if (!GAMES.has(game)) {
          return json({ error: "Unknown game" }, headers, 400);
        }

        const key = "game:" + game;
        const count = Number(await env.VISITORS.get(key) || "0") + 1;
        await env.VISITORS.put(key, String(count));
        return json({ game, count }, headers);
      }

      // Повертає статистику всіх ігор для адмін-панелі.
      if (url.pathname === "/game-stats" && request.method === "GET") {
        const entries = await Promise.all(
          [...GAMES].map(async game => [
            game,
            Number(await env.VISITORS.get("game:" + game) || "0")
          ])
        );
        const counts = Object.fromEntries(entries);
        const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
        return json({ counts, total }, headers);
      }

      if (url.pathname === "/" && request.method === "GET") {
        return json({ status: "ok" }, headers);
      }

      return json({ error: "Not found" }, headers, 404);
    } catch (error) {
      return json({ error: "Counter temporarily unavailable" }, headers, 500);
    }
  }
};
