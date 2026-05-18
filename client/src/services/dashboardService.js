import api, { extractErrorMessage } from '@/services/api';

async function getFilteredData(filters = {}, provider) {
  try {
    const params = { ...filters };
    if (provider) params.provider = provider;
    const { data } = await api.get('/dashboard', { params });
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Failed to load dashboard'));
  }
}

async function refreshDashboard(provider) {
  try {
    const { data } = await api.post('/dashboard/refresh', null, {
      params: provider ? { provider } : undefined,
    });
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Failed to refresh dashboard'));
  }
}

async function getRefreshStatus(provider) {
  try {
    const { data } = await api.get('/dashboard/status', {
      params: provider ? { provider } : undefined,
    });
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Failed to get refresh status'));
  }
}

export const dashboardService = { getFilteredData, refreshDashboard, getRefreshStatus };
