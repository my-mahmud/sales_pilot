import { isCancel } from "axios";

let started = false;

interface ZoneApi {
  onUnhandledError: (e: unknown) => void;
}
type ZoneGlobal = { __load_patch?: (name: string, fn: (global: unknown, zone: unknown, api: ZoneApi) => void) => void };

/**
 * ZoneContextManager loads zone.js, which logs every unhandled promise
 * rejection with console.error. React Query aborts a request (axios
 * CanceledError) whenever a page unmounts or a query refetches, so each
 * navigation printed several "CanceledError: canceled" errors. Drop only
 * those; every other unhandled rejection is still logged.
 */
function ignoreCancelledRequestsInZone(): void {
  const zone = (globalThis as { Zone?: ZoneGlobal }).Zone;
  zone?.__load_patch?.("salespilot_ignore_cancelled_requests", (_global, _zone, api) => {
    const original = api.onUnhandledError;
    api.onUnhandledError = (e: unknown) => {
      const rejection = (e as { rejection?: unknown } | null)?.rejection ?? e;
      if (isCancel(rejection)) return;
      original(e);
    };
  });
}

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
export async function startBrowserTelemetry(): Promise<void> {
  if (started || typeof window === "undefined") return;
  if (process.env.NEXT_PUBLIC_OTEL_ENABLED !== "true") return;
  started = true;

  // Loaded only when tracing is on. A static import would load zone.js (via
  // context-zone) on every page even with tracing off, and zone.js patches the
  // global Promise for the whole app.
  const [
    { WebTracerProvider, BatchSpanProcessor },
    { OTLPTraceExporter },
    { resourceFromAttributes },
    { ZoneContextManager },
    { registerInstrumentations },
    { XMLHttpRequestInstrumentation },
    { FetchInstrumentation },
    { DocumentLoadInstrumentation },
  ] = await Promise.all([
    import("@opentelemetry/sdk-trace-web"),
    import("@opentelemetry/exporter-trace-otlp-http"),
    import("@opentelemetry/resources"),
    import("@opentelemetry/context-zone"),
    import("@opentelemetry/instrumentation"),
    import("@opentelemetry/instrumentation-xml-http-request"),
    import("@opentelemetry/instrumentation-fetch"),
    import("@opentelemetry/instrumentation-document-load"),
  ]);

  const provider = new WebTracerProvider({
    resource: resourceFromAttributes({ "service.name": "browser" }),
    spanProcessors: [
      new BatchSpanProcessor(
        new OTLPTraceExporter({ url: process.env.NEXT_PUBLIC_OTEL_TRACES_URL || "/otel/v1/traces" }),
      ),
    ],
  });
  provider.register({ contextManager: new ZoneContextManager() });
  ignoreCancelledRequestsInZone();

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
