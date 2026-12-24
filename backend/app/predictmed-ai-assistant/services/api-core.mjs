function serviceError(status) {
  if (status === 401) return "Your session has expired. Sign in again.";
  if (status === 403) return "Your role does not have access to this assistant context.";
  if (status === 404) return "The selected patient or orchestration run is unavailable.";
  if (status === 422) return "The assistant request is invalid. Check your message and selected context.";
  if (status === 503) return "The assistant service is unavailable. Try again later.";
  return "The assistant service could not complete the request.";
}

export async function sendGroundedChat({ apiBaseUrl, endpoint, token, body, signal, fetchImpl = fetch, timeoutMs = 30000, onUnauthorized }) {
  const controller = new AbortController();
  const abortFromCaller = () => controller.abort();
  signal.addEventListener("abort", abortFromCaller, { once: true });
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetchImpl(apiBaseUrl.replace(/\/$/, "") + (endpoint ?? "/api/v1/assistant/chat"), {
      method: "POST",
      signal: controller.signal,
      body: JSON.stringify(body),
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
    if (response.status === 401) {
      onUnauthorized?.();
      throw new Error(serviceError(401));
    }
    if (!response.ok) throw new Error(serviceError(response.status));
    const data = await response.json().catch(() => null);
    if (!data || typeof data.reply !== "string" || !data.reply.trim() || !["education", "patient", "run"].includes(data.scope)) {
      throw new Error("The assistant returned an invalid or empty response.");
    }
    if (data.run_id !== undefined && data.run_id !== null && typeof data.run_id !== "string") {
      throw new Error("The assistant returned an invalid run reference.");
    }
    return data;
  } catch (error) {
    if (error?.name === "AbortError") {
      if (signal.aborted) throw error;
      throw new Error("The assistant request timed out. Try again.");
    }
    if (error instanceof TypeError) throw new Error("Could not reach the PredictMed assistant service.");
    throw error;
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", abortFromCaller);
  }
}
