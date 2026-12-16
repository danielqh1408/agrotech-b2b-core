export interface HealthResponse {
  status: "ok";
  service: string;
  environment: string;
}

export interface IdempotentMutationRequest<TPayload> {
  client_event_id: string;
  payload: TPayload;
}

export class ApiRequestError extends Error {
  public readonly statusCode: number;

  public constructor(statusCode: number, message: string) {
    super(message);
    this.name = "ApiRequestError";
    this.statusCode = statusCode;
  }
}

export function createClientEventId(): string {
  return crypto.randomUUID();
}

export function createMutationEnvelope<TPayload>(
  payload: TPayload,
  existingClientEventId?: string
): IdempotentMutationRequest<TPayload> {
  return {
    client_event_id: existingClientEventId ?? createClientEventId(),
    payload
  };
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly organizationId?: string;

  public constructor(
    baseUrl: string = import.meta.env.VITE_API_BASE_URL ?? "",
    organizationId?: string
  ) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.organizationId = organizationId;
  }

  public async getHealth(signal?: AbortSignal): Promise<HealthResponse> {
    return this.requestJson<HealthResponse>("/health", {
      method: "GET",
      signal
    });
  }

  public async postIdempotent<TPayload, TResponse>(
    path: string,
    envelope: IdempotentMutationRequest<TPayload>,
    signal?: AbortSignal
  ): Promise<TResponse> {
    return this.requestJson<TResponse>(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": envelope.client_event_id
      },
      body: JSON.stringify(envelope),
      signal
    });
  }

  private async requestJson<TResponse>(path: string, init: RequestInit): Promise<TResponse> {
    const headers = new Headers(init.headers);
    if (this.organizationId) {
      headers.set("X-Organization-Id", this.organizationId);
    }

    const response = await fetch(`${this.baseUrl}${path}`, {
      ...init,
      headers
    });

    if (!response.ok) {
      throw new ApiRequestError(response.status, `HTTP ${response.status}`);
    }

    return (await response.json()) as TResponse;
  }
}
