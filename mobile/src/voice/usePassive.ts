// Passive mode: the mic stays on (with a visible notification), speech is cut into segments
// on the phone, and segments are sent to the brain, which decides if they were meant for ASH.
import { requestRecordingPermissionsAsync, setAudioModeAsync, useAudioStream } from 'expo-audio';
import type { AudioStreamBuffer } from 'expo-audio';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { pcmToBase64, resample, Vad } from './vad';
import { createWakeWord, shouldUpload } from './wakeword';

const TARGET_RATE = 16000;

export type Segment = { pcmB64: string; sampleRate: number; wake: boolean; seconds: number };

export function usePassive(opts: { enabled: boolean; inFollowUp: () => boolean; onSegment: (s: Segment) => void }) {
  const { enabled, inFollowUp, onSegment } = opts;
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const vadRef = useRef<Vad | null>(null);
  const rateRef = useRef(TARGET_RATE);
  const detector = useMemo(createWakeWord, []);
  const cb = useRef({ inFollowUp, onSegment });
  cb.current = { inFollowUp, onSegment };

  const handleSegment = useCallback(
    async (seg: Int16Array) => {
      const pcm = resample(seg, rateRef.current, TARGET_RATE);
      const verdict = await detector.check(pcm);
      if (!shouldUpload(verdict, cb.current.inFollowUp(), detector)) return;
      cb.current.onSegment({
        pcmB64: pcmToBase64(pcm),
        sampleRate: TARGET_RATE,
        wake: verdict === 'wake',
        seconds: pcm.length / TARGET_RATE,
      });
    },
    [detector],
  );

  const onBuffer = useCallback(
    (buf: AudioStreamBuffer) => {
      if (!vadRef.current || buf.sampleRate !== rateRef.current) {
        rateRef.current = buf.sampleRate;
        vadRef.current = new Vad({ sampleRate: buf.sampleRate });
      }
      let samples = new Int16Array(buf.data);
      if (buf.channels > 1) {
        const mono = new Int16Array(samples.length / buf.channels);
        for (let i = 0; i < mono.length; i++) mono[i] = samples[i * buf.channels];
        samples = mono;
      }
      const vad = vadRef.current;
      for (const seg of vad.push(samples)) handleSegment(seg);
      setSpeaking(vad.isSpeaking);
    },
    [handleSegment],
  );

  const { stream, isStreaming } = useAudioStream({
    sampleRate: TARGET_RATE,
    channels: 1,
    encoding: 'int16',
    onBuffer,
  });

  useEffect(() => {
    let cancelled = false;
    (async () => {
      if (!enabled) {
        if (stream.isStreaming) {
          const last = vadRef.current?.flush();
          stream.stop();
          if (last) handleSegment(last);
        }
        return;
      }
      try {
        const perm = await requestRecordingPermissionsAsync();
        if (!perm.granted) throw new Error('Microphone permission denied');
        // Keeps recording alive in the background via the microphone foreground service,
        // which shows a permanent notification while listening (app.json: enableBackgroundRecording).
        await setAudioModeAsync({ allowsRecording: true, allowsBackgroundRecording: true, playsInSilentMode: true });
        if (!cancelled && !stream.isStreaming) await stream.start();
        setError(null);
      } catch (e: any) {
        setError(String(e?.message ?? e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [enabled, stream, handleSegment]);

  return { listening: isStreaming, speaking, error, detector: detector.name, onDevice: detector.onDevice };
}
