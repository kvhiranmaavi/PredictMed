import { useEffect, useRef, useState } from 'react';
import type { AssistantProps } from '../types';
import { useChat } from '../hooks/useChat';
import { Close, Pulse, Send, Trash } from './Icons';

export function Chat({ onClose, ...props }: AssistantProps & { onClose: () => void }) {
  const { messages, busy, error, send, clear, retry } = useChat(props);
  const [text, setText] = useState('');
  const end = useRef<HTMLDivElement>(null);
  const id = props.patientContext?.patientId;
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }); }, [messages, busy, error]);
  const suggestions = id
    ? ['Summarise this patient', 'Which fields are missing?', 'Explain data provenance', 'What is the progression risk?', 'Run the five-component research analysis']
    : ['What is CKD?', 'Explain eGFR', 'What is uACR?', 'What is an LMM slope?'];
  return (
    <>
      <header className="pma-head">
        <Pulse />
        <div><strong>PredictMed Assistant</strong><small>{props.mockMode ? 'Local simulated responses' : 'Grounded knowledge support'}</small></div>
        <button type="button" aria-label="Clear conversation" title="Clear conversation" onClick={clear}><Trash /></button>
        <button type="button" aria-label="Close assistant" onClick={onClose}><Close /></button>
      </header>
      <div className="pma-context">{id ? `Patient context: ${id}` : 'General education. No patient selected.'}</div>
      <div className="pma-log" role="log" aria-live="polite">
        <div className="pma-msg">Hello. I can explain kidney-health terms and the information available on your dashboard.</div>
        {!messages.length && <div className="pma-chips">{suggestions.map(s => <button type="button" key={s} onClick={() => send(s)}>{s}</button>)}</div>}
        {messages.map(m => (
          <div key={m.id} className={`pma-msg ${m.role === 'user' ? 'pma-user' : ''}`}>
            {m.scope && <span className={`pma-tag pma-${m.scope}`}>{m.scope === 'patient' ? 'Authorized patient record' : m.scope === 'run' ? 'Authorized orchestration run' : 'General education'}</span>}
            <span>{m.content}</span>
            {m.sources?.length ? <small className="pma-source">Sources: {m.sources.join(', ')}</small> : null}
            {m.research_only && <small className="pma-source">Research information only · not clinically validated</small>}
            {m.limitations?.length ? <details className="pma-limits"><summary>Limitations</summary><ul>{m.limitations.map(item => <li key={item}>{item}</li>)}</ul></details> : null}
          </div>
        ))}
        {busy && <div className="pma-msg pma-typing" role="status" aria-label="Assistant is typing"><i /><i /><i /></div>}
        {error && <div className="pma-error" role="alert">{error} <button type="button" onClick={retry}>Retry</button></div>}
        <div ref={end} />
      </div>
      <form className="pma-form" onSubmit={e => { e.preventDefault(); if (send(text)) setText(''); }}>
        <input aria-label="Message" placeholder="Ask about kidney health" maxLength={1000} value={text} onChange={e => setText(e.target.value)} />
        <button type="submit" aria-label="Send" disabled={busy || !text.trim()}><Send /></button>
      </form>
      <p className="pma-note">{props.mockMode ? 'Local simulated demo. Not a real AI service or patient assessment.' : 'Grounded research information only. Not a diagnosis, prescription, or clinically validated prediction.'}</p>
    </>
  );
}
