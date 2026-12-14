/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  // API calls are proxied by app/api/v1/[...path]/route.ts at request time. Rewrites
  // here would be resolved at build time and break when the internal API URL is only
  // provided when the container starts.
};

export default nextConfig;
