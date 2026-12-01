import type { NextConfig } from "next";

// Same build setup as the Rebirth Assistant frontend (Tailwind v4 through Turbopack).
const nextConfig: NextConfig = {
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
