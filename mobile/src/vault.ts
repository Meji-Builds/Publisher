// Vault unlock: fingerprint/PIN releases the device secret, which proves the unlock to the brain.
import { hmac } from '@noble/hashes/hmac.js';
import { sha256 } from '@noble/hashes/sha2.js';
import { bytesToHex, utf8ToBytes } from '@noble/hashes/utils.js';
import * as LocalAuthentication from 'expo-local-authentication';

import { Api, VaultItem } from './api';
import { readVaultSecret } from './config';

export function proofFor(secret: string, challenge: string): string {
  return bytesToHex(hmac(sha256, utf8ToBytes(secret), utf8ToBytes(challenge)));
}

export async function biometricsReady(): Promise<string | null> {
  if (!(await LocalAuthentication.hasHardwareAsync())) return 'This phone has no fingerprint or face unlock.';
  if (!(await LocalAuthentication.isEnrolledAsync())) return 'Set up a fingerprint or screen lock first.';
  return null;
}

export async function openVault(api: Api, query: string): Promise<VaultItem[]> {
  const problem = await biometricsReady();
  if (problem) throw new Error(problem);
  const { challenge } = await api.vaultChallenge();
  const secret = await readVaultSecret(); // prompts for fingerprint/PIN
  if (!secret) throw new Error('Vault secret not set up on this phone. Add it in Settings.');
  const { token } = await api.vaultUnlock(challenge, proofFor(secret, challenge));
  return api.vaultQuery(token, query);
}
