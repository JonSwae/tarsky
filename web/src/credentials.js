const STORAGE_KEY = "tarsky.bybit.credentials.v1";
const DEMO_STORAGE_KEY = "tarsky.bybit.demo.credentials.v1";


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


export function loadDemoCredentials(storage = window.localStorage) {
  const raw = storage.getItem(DEMO_STORAGE_KEY);
  if (!raw) return null;
  try {
    const credentials = JSON.parse(raw);
    if (!credentials.api_key || !credentials.secret) return null;
    return credentials;
  } catch {
    storage.removeItem(DEMO_STORAGE_KEY);
    return null;
  }
}


export function saveDemoCredentials(
  credentials,
  storage = window.localStorage,
) {
  storage.setItem(DEMO_STORAGE_KEY, JSON.stringify(credentials));
}


export function clearDemoCredentials(storage = window.localStorage) {
  storage.removeItem(DEMO_STORAGE_KEY);
}


export function preferredExchangeMode(storage = window.localStorage) {
  if (loadDemoCredentials(storage)) return "demo";
  return loadBrowserCredentials(storage)?.environment || "mainnet";
}
