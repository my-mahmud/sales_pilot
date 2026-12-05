import { registerOTel } from "@vercel/otel";

// Next.js calls register() once per server start. Without an endpoint
// (plain `npm run dev`) nothing is set up and nothing is sent.
export function register(): void {
  if (!process.env.OTEL_EXPORTER_OTLP_ENDPOINT) return;
  registerOTel({ serviceName: "web" });
}
