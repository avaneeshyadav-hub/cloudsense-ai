import api, { extractErrorMessage } from '@/services/api';

async function getAll() {
  try {
    const { data } = await api.get('/configurations');
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Failed to fetch configurations'));
  }
}

async function saveConfig(provider, config) {
  try {
    const { data } = await api.post(`/configure/${provider}`, { config });
    return data;
  } catch (err) {
    if (err.response?.status === 409) {
      try {
        const { data } = await api.put(`/configure/${provider}`, { config });
        return data;
      } catch (putErr) {
        throw new Error(extractErrorMessage(putErr, 'Failed to update configuration'));
      }
    }
    throw new Error(extractErrorMessage(err, 'Failed to save configuration'));
  }
}

async function getConfig(provider) {
  try {
    const { data } = await api.get(`/configure/${provider}`);
    return data;
  } catch (err) {
    if (err.response?.status === 404) return null;
    throw new Error(extractErrorMessage(err, 'Failed to fetch configuration'));
  }
}

export const configService = { getAll, saveConfig, getConfig };
