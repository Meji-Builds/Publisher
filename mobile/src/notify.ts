import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';

import type { Api, Notification } from './api';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

export async function setupNotifications(): Promise<boolean> {
  await Notifications.setNotificationChannelAsync('reminders', {
    name: 'Reminders',
    importance: Notifications.AndroidImportance.HIGH,
  });
  const { status } = await Notifications.requestPermissionsAsync();
  return status === 'granted';
}

/** Show a brain notification on the phone. */
export async function showLocal(n: Notification): Promise<void> {
  await Notifications.scheduleNotificationAsync({
    content: { title: n.title, body: n.body, data: { id: n.id, ref: n.ref } },
    trigger: { channelId: 'reminders' } as any,
  });
}

/**
 * Register for Expo push, used when the app isn't connected. Needs an EAS project id
 * (and Firebase credentials in EAS for Android). Skipped quietly if not configured.
 */
export async function registerPush(api: Api): Promise<string | null> {
  const projectId = (Constants.expoConfig?.extra as any)?.eas?.projectId;
  if (!Device.isDevice || !projectId) return null;
  try {
    const { data } = await Notifications.getExpoPushTokenAsync({ projectId });
    await api.registerDevice(data);
    return data;
  } catch {
    return null;
  }
}
