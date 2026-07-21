addEventListener("fetch", (event) => {
  event.respondWith(handleRequest(event.request));
});

async function handleRequest(request) {
  try {
    const url = new URL(request.url);
    const targetUrl = "https://api.telegram.org" + url.pathname + url.search;

    const init = {
      method: request.method,
      headers: {},
    };

    if (request.method !== "GET" && request.method !== "HEAD") {
      init.body = await request.text();
    }

    const originalHeaders = request.headers;
    for (const [key, value] of originalHeaders) {
      if (key.toLowerCase() !== "host") {
        init.headers[key] = value;
      }
    }

    const response = await fetch(targetUrl, init);
    return new Response(response.body, {
      status: response.status,
      headers: response.headers,
    });
  } catch (err) {
    return new Response(JSON.stringify({ error: err.message }), {
      status: 502,
      headers: { "Content-Type": "application/json" },
    });
  }
}
