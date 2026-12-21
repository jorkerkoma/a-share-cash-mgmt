const UPSTREAM_BASE =
  "https://raw.githubusercontent.com/jorkerkoma/a-share-cash-mgmt/main/dist/data";

const EXCEL_FILENAME = "A股现金管理汇总.xlsx";
const SHARD_NAME_RE = /^[A-Za-z0-9._-]+\.json$/;

const ROUTES = {
  "/data/meta.json": {
    file: "meta.json",
    contentType: "application/json; charset=utf-8",
    cacheControl: "public, max-age=60, must-revalidate",
    cdnCacheControl: "public, s-maxage=180, stale-while-revalidate=600",
  },
  "/data/prospects.json": {
    file: "prospects.json",
    contentType: "application/json; charset=utf-8",
    cacheControl: "public, max-age=120, must-revalidate",
    cdnCacheControl: "public, s-maxage=300, stale-while-revalidate=600",
    netlifyVary: "query=h",
  },
  "/data/records.json": {
    file: "records.json",
    contentType: "application/json; charset=utf-8",
    cacheControl: "public, max-age=300",
    cdnCacheControl: "public, s-maxage=300, stale-while-revalidate=600",
  },
  "/data/all.xlsx": {
    file: "all.xlsx",
    contentType:
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    cacheControl: "public, max-age=300",
    cdnCacheControl: "public, s-maxage=600, stale-while-revalidate=3600",
    disposition: `attachment; filename="cash_mgmt_all.xlsx"; filename*=UTF-8''${encodeURIComponent(
      EXCEL_FILENAME
    )}`,
  },
};

function resolveSpec(url) {
  const fixed = ROUTES[url.pathname];
  if (fixed) {
    return fixed;
  }
  if (url.pathname.startsWith("/data/shards/")) {
    const name = url.pathname.slice("/data/shards/".length);
    if (!SHARD_NAME_RE.test(name) || name.includes("..")) {
      return null;
    }
    const hasHash = Boolean(url.searchParams.get("h"));
    return {
      file: `shards/${name}`,
      contentType: "application/json; charset=utf-8",
      cacheControl: hasHash
        ? "public, max-age=31536000, immutable"
        : "public, max-age=300, must-revalidate",
      cdnCacheControl: hasHash
        ? "public, s-maxage=86400, stale-while-revalidate=604800"
        : "public, s-maxage=600, stale-while-revalidate=3600",
      netlifyVary: "query=h",
    };
  }
  return null;
}

export default async (request, context) => {
  const url = new URL(request.url);
  const spec = resolveSpec(url);
  if (!spec) {
    return context.next();
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  try {
    const upstream = await fetch(`${UPSTREAM_BASE}/${spec.file}`, {
      headers: {
        "User-Agent": "ashare-cash-radar-edge/1.1",
      },
      signal: controller.signal,
    });
    clearTimeout(timer);
    if (!upstream.ok) {
      return context.next();
    }

    const headers = new Headers({
      "Content-Type": spec.contentType,
      "Cache-Control": spec.cacheControl,
      "Netlify-CDN-Cache-Control": spec.cdnCacheControl,
      "X-Data-Source": "live-github",
    });
    if (spec.netlifyVary) {
      headers.set("Netlify-Vary", spec.netlifyVary);
    }
    if (spec.disposition) {
      headers.set("Content-Disposition", spec.disposition);
    }

    return new Response(upstream.body, {
      status: 200,
      headers,
    });
  } catch (_err) {
    clearTimeout(timer);
    return context.next();
  }
};

export const config = {
  path: [
    "/data/meta.json",
    "/data/prospects.json",
    "/data/records.json",
    "/data/all.xlsx",
    "/data/shards/*",
  ],
  cache: "manual",
  onError: "bypass",
};
