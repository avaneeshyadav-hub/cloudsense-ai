import api, { extractErrorMessage } from '@/services/api';

async function login(email, password) {
  try {
    const { data } = await api.post('/signin', { email, password });
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Invalid email or password'));
  }
}

async function signup(name, email, password) {
  try {
    const { data } = await api.post('/signup', { name, email, password });
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Signup failed'));
  }
}

async function updatePassword(currentPassword, newPassword) {
  try {
    const { data } = await api.put('/auth/password', { currentPassword, newPassword });
    return data;
  } catch (err) {
    throw new Error(extractErrorMessage(err, 'Failed to update password'));
  }
}

export const authService = { login, signup, updatePassword };
