import api, { extractErrorMessage } from '@/services/api';

async function sendMessage(message) {
  try {
    const { data } = await api.post('/chat', { message });
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Failed to send message'));
  }
}

export const chatService = { sendMessage };
