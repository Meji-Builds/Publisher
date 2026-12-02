// Active mode: tap to start, tap to stop, upload the clip.
import {
  RecordingPresets,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from 'expo-audio';
import { useCallback, useEffect, useRef } from 'react';

const MAX_SECONDS = 30;

export function useTalk(onClip: (uri: string) => void) {
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const state = useAudioRecorderState(recorder, 250);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const stop = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    if (!recorder.isRecording) return;
    await recorder.stop();
    if (recorder.uri) onClip(recorder.uri);
  }, [recorder, onClip]);

  const start = useCallback(async () => {
    const perm = await requestRecordingPermissionsAsync();
    if (!perm.granted) throw new Error('Microphone permission denied');
    await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true });
    await recorder.prepareToRecordAsync();
    recorder.record();
    timer.current = setTimeout(stop, MAX_SECONDS * 1000);
  }, [recorder, stop]);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  return { recording: state.isRecording, seconds: Math.floor((state.durationMillis ?? 0) / 1000), start, stop };
}
