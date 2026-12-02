import * as SecureStore from 'expo-secure-store';

// The Android app's session id on the brain. Device actions (SMS, WhatsApp) for this
// session, or for the terminal/brain itself, are carried out by this phone.
export const SESSION_ID = 'android';

export type Config = { url: string; token: string };

const URL_KEY = 'ash.url';
const TOKEN_KEY = 'ash.token';
const VAULT_KEY = 'ash.vault_secret';

export async function loadConfig(): Promise<Config | null> {
  const [url, token] = await Promise.all([SecureStore.getItemAsync(URL_KEY), SecureStore.getItemAsync(TOKEN_KEY)]);
  return url && token ? { url, token } : null;
}

export async function saveConfig(c: Config): Promise<void> {
  await SecureStore.setItemAsync(URL_KEY, c.url.trim().replace(/\/+$/, ''));
  await SecureStore.setItemAsync(TOKEN_KEY, c.token.trim());
}

/** Stores the vault secret so that reading it requires fingerprint/PIN every time. */
export async function saveVaultSecret(secret: string): Promise<void> {
  await SecureStore.setItemAsync(VAULT_KEY, secret.trim(), {
    requireAuthentication: true,
    authenticationPrompt: 'Protect the ASH vault with your fingerprint',
  });
}

export async function readVaultSecret(): Promise<string | null> {
  return SecureStore.getItemAsync(VAULT_KEY, {
    requireAuthentication: true,
    authenticationPrompt: 'Unlock the ASH vault',
  });
}

export async function hasVaultSecret(): Promise<boolean> {
  // A plain flag, so checking doesn't trigger a fingerprint prompt.
  return (await SecureStore.getItemAsync('ash.vault_set')) === '1';
}

export async function markVaultSet(): Promise<void> {
  await SecureStore.setItemAsync('ash.vault_set', '1');
}
