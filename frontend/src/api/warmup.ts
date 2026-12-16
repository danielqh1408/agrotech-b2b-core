import { ApiClient } from "./client";

export type WarmupStatus = "warming" | "ready" | "unavailable";

export interface WarmupResult {
  status: WarmupStatus;
  service: string | null;
  environment: string | null;
}

export async function warmupBackendHealth(
  client: ApiClient,
  timeoutMs = 8000
): Promise<WarmupResult> {
  const controller = new AbortController();
  const timeoutHandle = globalThis.setTimeout(() => {
    controller.abort();
  }, timeoutMs);

  try {
    const health = await client.getHealth(controller.signal);
    return {
      status: health.status === "ok" ? "ready" : "unavailable",
      service: health.service,
      environment: health.environment
    };
  } catch {
    return {
      status: "unavailable",
      service: null,
      environment: null
    };
  } finally {
    globalThis.clearTimeout(timeoutHandle);
  }
}
