const ALLOWED_ORIGINS = new Set([
  "https://stackovalenko-dot.github.io"
]);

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
      return new Response(JSON.stringify({ error: "Origin not allowed" }), {
        status: 403, headers
      });
    }

    if (url.pathname === "/stats" && request.method === "GET") {
      const visitors = Number(await env.VISITORS.get("total") || "0");
      return new Response(JSON.stringify({ visitors }), { headers });
    }

    if (url.pathname === "/visit" && request.method === "POST") {
      const visitors = Number(await env.VISITORS.get("total") || "0") + 1;
      await env.VISITORS.put("total", String(visitors));
      return new Response(JSON.stringify({ visitors }), { headers });
    }

    if (url.pathname === "/" && request.method === "GET") {
      return new Response(JSON.stringify({ status: "ok" }), { headers });
    }

    return new Response(JSON.stringify({ error: "Not found" }), {
      status: 404, headers
    });
  }
};
