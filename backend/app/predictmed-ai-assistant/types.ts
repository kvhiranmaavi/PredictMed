/** Only pass values that really exist. Omit anything unknown. */
export interface PatientContext {
  patientId: string;
  egfrHistory?: { visitMonth: number; egfr: number }[];
  uacr?: { value: number; unit: string };
  lmmSlopePerYear?: number;
  prediction?: { probability: number; horizonMonths: number; modelVersion?: string; predictedAt?: string };
  testingGaps?: { testName: string; status: 'missing' | 'outdated'; lastMeasured?: string }[];
}
export type AnswerScope = 'education' | 'patient' | 'run';
/* API contract (proposed). Change these and services/api.ts to match the backend. */
export interface ChatRequest { message: string; history: { role: 'user' | 'assistant'; content: string }[]; patientContext?: PatientContext }
export interface ChatResponse { reply: string; scope: AnswerScope; sources?: string[]; limitations?: string[]; research_only?: true; not_clinically_validated?: true; run_id?: string | null }
export interface Message { id: number; role: 'user' | 'assistant'; content: string; scope?: AnswerScope; sources?: string[]; limitations?: string[]; research_only?: true; not_clinically_validated?: true; run_id?: string | null }
export interface AssistantProps {
  apiBaseUrl?: string;           // '' means same origin
  endpoint?: string;             // default /api/assistant/chat
  getToken?: () => string | null;
  patientContext?: PatientContext;
  runId?: string;
  mockMode?: boolean;            // default false
  onUnauthorized?: () => void;
  onRunCreated?: (runId: string) => void;
}
