import path from "node:path";
import type { NextConfig } from "next";

const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";
const pages = process.env.CLOUDFLARE_PAGES === "1";

const nextConfig: NextConfig = {
  agentRules: false,
  turbopack: { root: path.resolve(process.cwd(), "..") },
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  ...(pages ? { output: "export", trailingSlash: true } : {
    async redirects() {
      return [
        { source: "/project/:id([a-zA-Z0-9_-]+)/play", destination: "/project/play?id=:id", permanent: false },
        { source: "/project/:id((?!play$)[a-zA-Z0-9_-]+)", destination: "/project?id=:id", permanent: false },
      ];
    },
    async rewrites() {
      return [
        { source: "/api/:path*", destination: `${backend}/api/:path*` },
        { source: "/media/:path*", destination: `${backend}/media/:path*` },
      ];
    },
  }),
};

export default nextConfig;
