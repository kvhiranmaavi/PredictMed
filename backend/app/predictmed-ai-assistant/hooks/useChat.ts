import { useEffect, useRef, useState } from 'react';
import type { AssistantProps, Message } from '../types';
import { sendChat } from '../services/api';

export function useChat(props: AssistantProps) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const ctl = useRef<AbortController | null>(null);
  const nextId = useRef(0);

  async function request(all: Message[]) {
    ctl.current?.abort();
    const current = (ctl.current = new AbortController());
    setBusy(true); setError('');
    try {
      const res = await sendChat({
        message: all[all.length - 1].content,
        history: all.slice(0, -1).slice(-10).map(({ role, content }) => ({ role, content })),
        patientContext: props.patientContext,
      }, props, current.signal);
      if (!current.signal.aborted) setMessages([...all, {
        id: ++nextId.current,
        role: 'assistant',
        content: res.reply,
        scope: res.scope,
        sources: res.sources,
        limitations: res.limitations,
        research_only: res.research_only,
        not_clinically_validated: res.not_clinically_validated,
        run_id: res.run_id,
      }]);
      if (!current.signal.aborted && res.run_id) props.onRunCreated?.(res.run_id);
    } catch (e) {
      if (!current.signal.aborted) setError((e as Error).message);
    } finally {
      if (!current.signal.aborted) setBusy(false);
    }
  }
  function send(text: string) {
    const content = text.trim();
    if (!content || busy) return false;
    const all: Message[] = [...messages, { id: ++nextId.current, role: 'user', content }];
    setMessages(all);
    void request(all);
    return true;
  }
  function clear() { ctl.current?.abort(); setMessages([]); setBusy(false); setError(''); }
  useEffect(() => () => ctl.current?.abort(), []);
  return { messages, busy, error, send, clear, retry: () => void request(messages) };
}
