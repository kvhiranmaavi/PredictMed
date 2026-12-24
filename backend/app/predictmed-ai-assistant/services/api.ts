import type { AssistantProps, ChatRequest, ChatResponse } from '../types';
import { mockReply } from './mock';
import { sendGroundedChat } from './api-core.mjs';

export async function sendChat(req: ChatRequest, options: AssistantProps, signal: AbortSignal): Promise<ChatResponse> {
  if (options.mockMode) return mockReply(req);
  if (options.apiBaseUrl === undefined) throw new Error('Not connected. Set apiBaseUrl or enable mockMode.');

  return sendGroundedChat<ChatResponse>({
    apiBaseUrl: options.apiBaseUrl,
    endpoint: options.endpoint,
    token: options.getToken?.(),
    signal,
    onUnauthorized: options.onUnauthorized,
    body: {
      message: req.message,
      history: req.history.slice(-10),
      ...(options.patientContext?.patientId ? { patient_id: options.patientContext.patientId } : {}),
      ...(options.runId ? { run_id: options.runId } : {}),
    },
  });
}
