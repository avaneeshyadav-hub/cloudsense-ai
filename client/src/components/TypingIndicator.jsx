import { memo } from 'react';
import { Bot } from 'lucide-react';

const TypingIndicator = () => (
  <div className="flex gap-2.5">
    <div className="w-7 h-7 rounded-full bg-[var(--color-accent)]/15 flex items-center justify-center shrink-0">
      <Bot className="w-3.5 h-3.5 text-[var(--color-accent)]" />
    </div>
    <div
      className="rounded-2xl rounded-tl-md px-3.5 py-2.5 flex items-center gap-1.5"
      style={{ backgroundColor: 'var(--bg-chat-assistant)' }}
    >
      <span className="w-1.5 h-1.5 rounded-full animate-bounce [animation-delay:0ms]" style={{ backgroundColor: 'var(--text-muted)' }} />
      <span className="w-1.5 h-1.5 rounded-full animate-bounce [animation-delay:150ms]" style={{ backgroundColor: 'var(--text-muted)' }} />
      <span className="w-1.5 h-1.5 rounded-full animate-bounce [animation-delay:300ms]" style={{ backgroundColor: 'var(--text-muted)' }} />
    </div>
  </div>
);

export default memo(TypingIndicator);
