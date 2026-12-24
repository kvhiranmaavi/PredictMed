export function sendGroundedChat<T = unknown>(options: {
  apiBaseUrl: string;
  endpoint?: string;
  token?: string | null;
  body: unknown;
  signal: AbortSignal;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
  onUnauthorized?: () => void;
}): Promise<T>;
