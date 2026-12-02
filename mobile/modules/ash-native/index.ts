import { requireOptionalNativeModule } from 'expo';

export type PhoneActivity = {
  screenOn: boolean;
  inCall: boolean;
  foregroundPackage: string;
  category: string;
  idle: boolean;
  usageAccess: boolean;
};

type AshNativeModule = {
  sendSms(number: string, body: string): Promise<boolean>;
  hasUsageAccess(): boolean;
  openUsageAccessSettings(): void;
  getActivity(): Promise<PhoneActivity>;
};

// Null in Expo Go or on iOS: callers fall back (SMS composer, no activity reports).
export const AshNative = requireOptionalNativeModule<AshNativeModule>('AshNative');
