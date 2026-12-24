import type { ChatRequest, ChatResponse, PatientContext } from '../types';

const edu = (reply: string): ChatResponse => ({ scope: 'education', reply });
const pat = (reply: string): ChatResponse => ({ scope: 'patient', reply });
const NONE = 'No patient is selected, so I have no patient-specific information.';

function answer(q: string, p?: PatientContext): ChatResponse {
  if (/diagnos|prescri|medication|drug|dose|treat/.test(q))
    return edu('I can’t diagnose, prescribe or recommend medication changes. Those decisions belong to the treating clinician.');
  if (/predict|progression|probability|risk/.test(q)) {
    const r = p?.prediction;
    if (r) return pat(`The model estimates a ${(r.probability * 100).toFixed(0)}% probability of progression within ${r.horizonMonths} months. This is an estimate, not a certain outcome.`);
    return p ? pat('No progression prediction is available for this patient.') : edu(`A progression prediction estimates the chance of worsening within a set period. ${NONE}`);
  }
  if (/missing|outdated|gap|tests/.test(q)) {
    if (!p) return edu(`Kidney monitoring usually relies on eGFR and uACR. ${NONE}`);
    if (!p.testingGaps) return pat('No testing-gap results were provided, so I can’t tell whether tests are missing or outdated.');
    return pat(p.testingGaps.map(g => `${g.testName}: ${g.status}`).join('\n') || 'The supplied results list no testing gaps.');
  }
  if (/slope|lmm|mixed/.test(q))
    return edu('A linear mixed-effects model (LMM) estimates a patient’s average eGFR change per year, informed by the wider population. A negative slope means declining eGFR. It is an estimate, not a measurement.' + (p?.lmmSlopePerYear != null ? `\n\nSupplied slope for this patient: ${p.lmmSlopePerYear} per year.` : ''));
  if (/patient|summar|trend|history/.test(q)) {
    if (!p) return edu(NONE);
    const history = p.egfrHistory?.map(x => `month ${x.visitMonth}: ${x.egfr}`).join('; ');
    return pat(`eGFR history: ${history || 'not available'}\nuACR: ${p.uacr ? `${p.uacr.value} ${p.uacr.unit}` : 'not available'}\nLMM slope: ${p.lmmSlopePerYear ?? 'not available'}`);
  }
  if (/uacr|albumin/.test(q))
    return edu('uACR is the urine albumin-to-creatinine ratio. KDIGO categories: A1 below 30 mg/g, A2 30 to 300 mg/g, A3 above 300 mg/g. It differs from UPCR, which measures total protein.');
  if (/egfr|filtration/.test(q))
    return edu('eGFR estimates how much blood the kidneys filter, in mL/min/1.73 m². It is calculated mainly from blood creatinine, age and sex. One low value does not establish CKD: the abnormality must persist for more than 3 months.');
  if (/ckd|kidney/.test(q))
    return edu('Chronic kidney disease (CKD) is abnormal kidney structure or function lasting more than 3 months. It is staged using eGFR and albuminuria.');
  if (/dashboard|chart/.test(q))
    return edu('Keep three things apart on a kidney dashboard: measured eGFR values, the estimated slope, and any predicted progression probability.');
  return edu('This demo only covers CKD, eGFR, uACR, trends, slope, predictions and testing gaps.');
}

export const mockReply = ({ message, patientContext }: ChatRequest) =>
  new Promise<ChatResponse>(resolve => setTimeout(() => resolve(answer(message.toLowerCase(), patientContext)), 600));
