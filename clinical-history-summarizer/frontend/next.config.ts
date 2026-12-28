import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The Docker image serves the built files from the API.
  output: process.env.NEXT_OUTPUT === "export" ? "export" : undefined,
};

export default nextConfig;
