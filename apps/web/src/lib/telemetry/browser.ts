import { WebTracerProvider, BatchSpanProcessor } from "@opentelemetry/sdk-trace-web";
import { OTLPTraceExporter } from "@opentelemetry/exporter-trace-otlp-http";
import { resourceFromAttributes } from "@opentelemetry/resources";
import { ZoneContextManager } from "@opentelemetry/context-zone";
import { registerInstrumentations } from "@opentelemetry/instrumentation";
import { XMLHttpRequestInstrumentation } from "@opentelemetry/instrumentation-xml-http-request";
import { FetchInstrumentation } from "@opentelemetry/instrumentation-fetch";
import { DocumentLoadInstrumentation } from "@opentelemetry/instrumentation-document-load";

let started = false;

const escapeRegExp = (value: string): string => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/**
 * Starts browser tracing. Axios (src/lib/api/client.ts) uses XMLHttpRequest, so
 * the XHR instrumentation is the one that adds `traceparent` to API calls.
 *
 * NEXT_PUBLIC_* values are compiled in at build time:
 * - NEXT_PUBLIC_OTEL_ENABLED=true          turns it on
 * - NEXT_PUBLIC_OTEL_TRACES_URL (optional) where spans go; defaults to the
 *   same-origin Caddy route /otel/v1/traces (production)
 */
export function startBrowserTelemetry(): void {
  if (started || typeof window === "undefined") return;
  if (process.env.NEXT_PUBLIC_OTEL_ENABLED !== "true") return;
  started = true;

  const provider = new WebTracerProvider({
    resource: resourceFromAttributes({ "service.name": "browser" }),
    spanProcessors: [
      new BatchSpanProcessor(
        new OTLPTraceExporter({ url: process.env.NEXT_PUBLIC_OTEL_TRACES_URL || "/otel/v1/traces" }),
      ),
    ],
  });
  provider.register({ contextManager: new ZoneContextManager() });

  // Send traceparent only to our own origins (web + API), never to third parties.
  const origins = new Set<string>([window.location.origin]);
  if (process.env.NEXT_PUBLIC_API_URL) {
    origins.add(new URL(process.env.NEXT_PUBLIC_API_URL, window.location.origin).origin);
  }
  const propagateTraceHeaderCorsUrls = [...origins].map((o) => new RegExp(`^${escapeRegExp(o)}`));

  registerInstrumentations({
    instrumentations: [
      new DocumentLoadInstrumentation(),
      new XMLHttpRequestInstrumentation({ propagateTraceHeaderCorsUrls }),
      new FetchInstrumentation({ propagateTraceHeaderCorsUrls }),
    ],
  });
}
