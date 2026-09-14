import type { NextConfig } from "next";
const config: NextConfig = {
  output: "export",
  // Keep development compilation from overwriting production build artifacts.
  distDir: process.env.NODE_ENV === "development" ? ".next" : ".next-production",
  trailingSlash: true,
  images: { unoptimized: true },
  poweredByHeader: false,
};
export default config;
