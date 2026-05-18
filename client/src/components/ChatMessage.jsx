import { memo } from 'react';
import { Bot, User } from 'lucide-react';

const ChatMessage = ({ message }) => {
  if (!message) return null;

  const isUser = message.role === 'user';
  const text = message.content ?? '';

  return (
    <div className={`flex gap-2.5 ${isUser ? 'flex-row-reverse' : 'flex-row'}`}>
      <div
        className={`
          w-7 h-7 rounded-full flex items-center justify-center shrink-0
          ${isUser ? 'bg-[var(--color-accent)]' : 'bg-[var(--color-accent)]/15'}
        `}
      >
        {isUser ? (
          <User className="w-3.5 h-3.5 text-white" />
        ) : (
          <Bot className="w-3.5 h-3.5 text-[var(--color-accent)]" />
        )}
      </div>
      {isUser ? (
        <div
          className="max-w-[75%] px-3.5 py-2.5 rounded-2xl text-sm leading-snug whitespace-pre-wrap bg-[var(--color-accent)] text-white rounded-tr-md"
        >
          {text}
        </div>
      ) : (
        <div
          className="max-w-[85%] px-3.5 py-2.5 rounded-2xl rounded-tl-md text-sm leading-snug chat-html-content"
          style={{ backgroundColor: 'var(--bg-chat-assistant)', color: 'var(--text-primary)' }}
          dangerouslySetInnerHTML={{ __html: text }}
        />
      )}
    </div>
  );
};

export default memo(ChatMessage);
