import { useState } from 'react';
import type { AssistantProps } from '../types';
import { Chat } from './Chat';
import { Pulse } from './Icons';
import '../styles/assistant.css';

export function PredictMedAssistant(props: AssistantProps) {
  const [open, setOpen] = useState(false);
  return (
    <div className="pma">
      {/* Stays mounted so history survives closing. The key resets it when the patient changes. */}
      <section className="pma-window" hidden={!open} aria-label="PredictMed Assistant" onKeyDown={e => e.key === 'Escape' && setOpen(false)}>
        <Chat key={props.patientContext?.patientId ?? 'general'} {...props} onClose={() => setOpen(false)} />
      </section>
      <button type="button" className="pma-fab" aria-expanded={open} aria-label={open ? 'Close assistant' : 'Open assistant'} onClick={() => setOpen(!open)}><Pulse /></button>
    </div>
  );
}
