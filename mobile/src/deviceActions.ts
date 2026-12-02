// Carries out actions Meji already confirmed: SMS (direct, or the composer as fallback) and WhatsApp.
import * as SMS from 'expo-sms';
import { Linking, PermissionsAndroid, Platform } from 'react-native';

import { AshNative } from '../modules/ash-native';
import type { Action, Api } from './api';
import { SESSION_ID } from './config';

const done = new Set<string>();

/** This phone handles device actions from its own session and from non-client sessions (e.g. the terminal). */
export function isMine(a: Action): boolean {
  return !a.session || a.session === SESSION_ID || !a.session.startsWith('pwa-');
}

async function smsPermission(): Promise<boolean> {
  if (Platform.OS !== 'android') return false;
  const res = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.SEND_SMS, {
    title: 'Send SMS',
    message: 'ASH sends texts you have confirmed, straight from your number.',
    buttonPositive: 'Allow',
  });
  return res === PermissionsAndroid.RESULTS.GRANTED;
}

export async function runDeviceAction(api: Api, a: Action): Promise<string> {
  if (a.status !== 'confirmed' || done.has(a.id) || !isMine(a)) return '';
  done.add(a.id);
  const p = a.payload;
  try {
    if (a.kind === 'send_sms') {
      if (AshNative && (await smsPermission())) {
        await AshNative.sendSms(p.number, p.body);
        await api.report(a.id, true, 'sent');
        return `Text sent to ${p.to_name}.`;
      }
      // Fallback: the messaging app opens pre-filled and Meji taps send.
      const { result } = await SMS.sendSMSAsync([p.number], p.body);
      await api.report(a.id, result !== 'cancelled', `composer: ${result}`);
      return result === 'cancelled' ? 'Text not sent.' : `Text to ${p.to_name} ready in Messages.`;
    }
    if (a.kind === 'whatsapp') {
      await Linking.openURL(p.url);
      await api.report(a.id, true, 'opened WhatsApp');
      return 'WhatsApp is open with the message. Tap send.';
    }
  } catch (e: any) {
    await api.report(a.id, false, String(e?.message ?? e)).catch(() => {});
    return `Couldn't send: ${e?.message ?? e}`;
  }
  return '';
}
