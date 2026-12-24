const Icon = ({ d }: { d: string }) => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>
);
export const Pulse = () => <Icon d="M3 12h4l3-8 4 16 3-8h4" />;
export const Close = () => <Icon d="M6 6l12 12M18 6L6 18" />;
export const Trash = () => <Icon d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" />;
export const Send = () => <Icon d="M4 12l16-8-6 16-3-6z" />;
