const TOKEN_EXPIRY_BUFFER_MS = 60_000;

function decodePayload(token) {
  try {
    const base64 = token.split(".")[1];
    if (!base64) return null;
    const json = atob(base64.replace(/-/g, "+").replace(/_/g, "/"));
    return JSON.parse(json);
  } catch {
    return null;
  }
}

export function isTokenExpired(token) {
  if (!token) return true;
  const payload = decodePayload(token);
  if (!payload?.exp) return true;
  return Date.now() >= payload.exp * 1000 - TOKEN_EXPIRY_BUFFER_MS;
}

export function getTokenExpiryMs(token) {
  if (!token) return 0;
  const payload = decodePayload(token);
  if (!payload?.exp) return 0;
  return payload.exp * 1000 - TOKEN_EXPIRY_BUFFER_MS - Date.now();
}
