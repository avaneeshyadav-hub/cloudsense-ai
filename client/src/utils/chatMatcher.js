import chatData from '@/data/chat.json';

export const matchResponse = (userMessage) => {
  const message = String(userMessage ?? '').toLowerCase().trim();
  const { keywords, responses } = chatData;

  for (const [category, words] of Object.entries(keywords)) {
    if (words.some((word) => message.includes(word))) {
      return responses[category] || responses.default;
    }
  }

  return responses.unknown || responses.default;
};
