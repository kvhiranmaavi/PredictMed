export const orchestrationComponents: readonly string[];
export const componentLabels: Record<string, string>;
export function canRequestPatientAnalysis(role: string): boolean;
export function handleRequestFailure(cause: unknown, onExpired: () => void): string;
export function presentExecution(execution: {
  agent: string;
  status: "running" | "success" | "failed" | "skipped";
  duration_ms?: number;
  reason?: string | null;
  output?: Record<string, unknown> | null;
}): {
  name: string;
  status: "running" | "success" | "failed" | "skipped";
  duration: string | null;
  reason: string | null;
  output: Record<string, unknown> | null;
  researchModelOutput: string | null;
  researchOnly: boolean;
};
export function backendRequest<T = unknown>(
  path: string,
  options?: {
    token?: string;
    body?: unknown;
    fetchImpl?: typeof fetch;
  },
): Promise<T>;
export function requestPatientAnalysis<T = unknown>(
  patientId: string,
  components: string[],
  role: string,
  token: string,
  fetchImpl?: typeof fetch,
): Promise<T>;
export function loadRunDetails<R = unknown, E = unknown, A = unknown>(
  runId: string,
  token: string,
  fetchImpl?: typeof fetch,
): Promise<{ run: R; executions: E[]; audit: A[] }>;
