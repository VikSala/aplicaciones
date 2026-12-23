/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'standalone',
  async headers() {
    return [
      { source: '/sw.js', headers: [{key: 'Cache-Control', value: 'no-store'}] },
      { source: '/:path*', headers: [
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'X-Frame-Options', value: 'DENY' },
      { key: 'Referrer-Policy', value: 'same-origin' },
      { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' }
    ] },
    { source: '/api/v1/calendar-feeds/:path*', headers: [
      { key: 'Referrer-Policy', value: 'no-referrer' },
      { key: 'Cache-Control', value: 'private, no-store' },
      { key: 'X-Robots-Tag', value: 'noindex' }
    ] }];
  },
  async rewrites() {
    return [{ source: '/api/v1/:path*', destination: `${process.env.BACKEND_INTERNAL_URL || 'http://localhost:8000'}/api/v1/:path*` }];
  }
};
export default nextConfig;
