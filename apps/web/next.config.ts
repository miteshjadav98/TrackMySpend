import type { NextConfig } from "next";

// The browser only ever talks to this origin. `/api/*` is forwarded to FastAPI, so the
// session cookie is first-party and there is no CORS surface. In production the load
// balancer does the same path routing and this rewrite is unused.
const apiOrigin = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // This policy lasts for the document, including client-side navigation into chat.
  { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(self)" },
];

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  experimental: {
    agentUpgrade: "security",
  },
  output: "standalone",
  transpilePackages: ["@moneymoney/contracts"],
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
