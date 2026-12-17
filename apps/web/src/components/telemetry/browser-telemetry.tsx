"use client";

import { useEffect } from "react";
import { startBrowserTelemetry } from "@/lib/telemetry/browser";

export function BrowserTelemetry(): null {
  useEffect(() => {
    void startBrowserTelemetry();
  }, []);
  return null;
}
