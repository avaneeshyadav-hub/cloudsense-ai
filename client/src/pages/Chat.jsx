import { useState, useRef, useEffect, useCallback } from 'react';
import { ArrowUp, Cpu, DollarSign, TrendingUp } from 'lucide-react';
import { useApp } from '@/context/AppContext';
import { chatService } from '@/services/chatService';
import ChatMessage from '@/components/ChatMessage';
import TypingIndicator from '@/components/TypingIndicator';
import BrandName from '@/components/BrandName';
import toast from 'react-hot-toast';

// Generic capabilities shown on the empty-state welcome screen.
// The backend LLM router determines the actual cloud provider from each query.
const CAPABILITIES = [
  { icon: Cpu,        label: 'Resource Analysis',  description: 'EC2, Compute Engine, instances & services' },
  { icon: DollarSign, label: 'Billing Insights',    description: 'AWS Cost Explorer & GCP Cloud Billing' },
  { icon: TrendingUp, label: 'Monitoring',           description: 'CloudWatch metrics & GCP Cloud Monitoring' },
];

const Chat = () => {
  const { chatMessages, addChatMessage } = useApp();
  const [input, setInput] = useState('');
  const [isTyping, setIsTyping] = useState(false);
  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);

  const hasMessages = chatMessages.length > 0;

  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, []);

  useEffect(() => {
    if (hasMessages) scrollToBottom();
  }, [chatMessages, isTyping, hasMessages, scrollToBottom]);

  const sendingRef = useRef(false);

  const handleSend = useCallback(async () => {
    const trimmed = input.trim();
    if (!trimmed || isTyping || sendingRef.current) return;

    sendingRef.current = true;
    const userMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      content: trimmed,
      timestamp: new Date().toISOString(),
    };

    addChatMessage(userMessage);
    setInput('');
    setIsTyping(true);

    try {
      const aiResponse = await chatService.sendMessage(trimmed);
      addChatMessage(aiResponse);
    } catch {
      toast.error('Failed to get response. Please try again.');
    } finally {
      sendingRef.current = false;
      setIsTyping(false);
      inputRef.current?.focus();
    }
  }, [input, isTyping, addChatMessage]);

  const handleKeyDown = useCallback(
    (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    },
    [handleSend]
  );

  const inputBar = (
    <div className="max-w-3xl mx-auto flex flex-col gap-2 w-full">
      <div className="flex gap-2">
        <input
          ref={inputRef}
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask about your cloud resources..."
          className="input-field flex-[9]"
          disabled={isTyping}
          aria-label="Chat message input"
        />
        <button
          onClick={handleSend}
          disabled={!input.trim() || isTyping}
          className="flex-[1] min-w-[48px] max-w-[60px] bg-[var(--color-accent)] hover:bg-[var(--color-accent-hover)]
                     text-white rounded-xl flex items-center justify-center
                     transition-all duration-200 disabled:opacity-40 disabled:cursor-not-allowed"
          aria-label="Send message"
        >
          <ArrowUp className="w-5 h-5" />
        </button>
      </div>
    </div>
  );

  if (!hasMessages) {
    return (
      <div className="flex flex-col h-full items-center justify-center px-4">
        <div className="max-w-2xl w-full text-center mb-8">
          <h1 className="text-2xl mb-2">
            <span style={{ color: 'var(--text-primary)' }}>Hello! I'm </span>
            <BrandName className="text-2xl" />
          </h1>
          <p className="text-sm" style={{ color: 'var(--text-secondary)' }}>
            Your intelligent cloud assistant. Ask me anything about your AWS or GCP infrastructure:
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-6">
            {CAPABILITIES.map(({ icon: Icon, label, description }) => (
              <div
                key={label}
                className="rounded-xl p-4 text-left border transition-colors"
                style={{
                  backgroundColor: 'var(--bg-card)',
                  borderColor: 'var(--border-light)',
                }}
              >
                <div className="w-8 h-8 rounded-lg bg-[var(--color-accent)]/10 flex items-center justify-center mb-2">
                  <Icon className="w-4 h-4 text-[var(--color-accent)]" />
                </div>
                <p className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>
                  {label}
                </p>
                <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                  {description}
                </p>
              </div>
            ))}
          </div>
        </div>

        <div className="w-full max-w-3xl px-4">{inputBar}</div>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full">
      <div
        className="hidden lg:flex items-center px-6 py-3 border-b"
        style={{
          backgroundColor: 'var(--bg-card)',
          borderColor: 'var(--border-light)',
        }}
      >
        <BrandName suffix="Chat" className="text-base" />
      </div>

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 py-4 space-y-3">
        {chatMessages.map((msg) => (
          <ChatMessage key={msg.id} message={msg} />
        ))}
        {isTyping && <TypingIndicator />}
        <div ref={messagesEndRef} />
      </div>

      <div
        className="border-t p-3"
        style={{
          backgroundColor: 'var(--bg-card)',
          borderColor: 'var(--border-light)',
        }}
      >
        {inputBar}
      </div>
    </div>
  );
};

export default Chat;
