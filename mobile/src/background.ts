// Phone activity reports (busy detection) and contact sync.
import * as Contacts from 'expo-contacts/legacy';

import { AshNative } from '../modules/ash-native';
import type { Api } from './api';

export async function reportActivity(api: Api): Promise<{ free: boolean; why: string } | null> {
  if (!AshNative) return null;
  const a = await AshNative.getActivity();
  return api.activity({ screen_on: a.screenOn, in_call: a.inCall, idle: a.idle });
}

export function usageAccessGranted(): boolean {
  return AshNative?.hasUsageAccess() ?? false;
}

export function openUsageAccess(): void {
  AshNative?.openUsageAccessSettings();
}

export async function syncContacts(api: Api): Promise<number> {
  const { status } = await Contacts.requestPermissionsAsync();
  if (status !== 'granted') throw new Error('Contacts permission denied');
  const { data } = await Contacts.getContactsAsync({
    fields: [Contacts.Fields.PhoneNumbers, Contacts.Fields.Emails],
  });
  const list = data
    .filter((c) => c.name && ((c.phoneNumbers?.length ?? 0) > 0 || (c.emails?.length ?? 0) > 0))
    .map((c) => ({
      name: c.name,
      phones: (c.phoneNumbers ?? []).map((p) => p.number ?? '').filter(Boolean),
      emails: (c.emails ?? []).map((e) => e.email ?? '').filter(Boolean),
    }));
  let total = 0;
  for (let i = 0; i < list.length; i += 500) {
    total += (await api.syncContacts(list.slice(i, i + 500))).synced;
  }
  return total;
}
