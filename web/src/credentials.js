const STORAGE_KEY = "tarsky.bybit.credentials.v1";


export function loadBrowserCredentials(storage = window.localStorage) {
  const raw = storage.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    const credentials = JSON.parse(raw);
    if (!credentials.api_key || !credentials.secret) return null;
    return credentials;
  } catch {
    storage.removeItem(STORAGE_KEY);
    return null;
  }
}


export function saveBrowserCredentials(
  credentials,
  storage = window.localStorage,
) {
  storage.setItem(STORAGE_KEY, JSON.stringify(credentials));
}


export function clearBrowserCredentials(storage = window.localStorage) {
  storage.removeItem(STORAGE_KEY);
}
