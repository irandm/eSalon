import type { NextConfig } from "next";
const config: NextConfig = {
  output: "export",
  // In export mode distDir names the exported site; isolate the dev cache too.
  distDir: process.env.NODE_ENV === "development" ? ".next-dev" : "out",
  trailingSlash: true,
  images: { unoptimized: true },
  poweredByHeader: false,
};
export default config;
