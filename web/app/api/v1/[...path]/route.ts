import type { NextRequest } from "next/server";

/**
 * Runtime proxy from the dashboard to the API.
 *
 * `next.config.mjs` rewrites are evaluated when the standalone server is *built*, so an
 * internal API URL supplied at container start never took effect and every /api/v1 call
 * returned 500 inside the image. This route handler reads the environment per request,
 * which makes the same image usable in any environment.
 */
export const dynamic = "force-dynamic";

const UPSTREAM = () => process.env.SERVERPILOT_API_INTERNAL_URL ?? "http://localhost:8000";

async function forward(request: NextRequest, context: { params: { path: string[] } }) {
  const suffix = context.params.path.join("/");
  const url = `${UPSTREAM().replace(/\/$/, "")}/api/v1/${suffix}${request.nextUrl.search}`;

  const headers = new Headers(request.headers);
  headers.delete("host");
  // fetch decompresses the upstream body, so the encoding headers must not be relayed.
  headers.delete("accept-encoding");

  const hasBody = !["GET", "HEAD"].includes(request.method);
  const body = hasBody ? await request.arrayBuffer() : undefined;

  let upstream: Response;
  try {
    upstream = await fetch(url, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return Response.json(
      { error: { code: "api_unreachable", message: "the API upstream is unreachable" } },
      { status: 502 },
    );
  }

  const responseHeaders = new Headers(upstream.headers);
  responseHeaders.delete("content-encoding");
  responseHeaders.delete("content-length");
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}

export const GET = forward;
export const POST = forward;
export const PUT = forward;
export const PATCH = forward;
export const DELETE = forward;
export const HEAD = forward;
