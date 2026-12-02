// Wake word gate for passive mode.
//
// v1 ships the "transcript" detector: every speech segment goes to the brain, which
// transcribes it and checks whether it starts with / contains "Ash" (the addressee check).
// That is acceptable only in interim cloud mode.
//
// The on-device detector (spec v1.1) plugs in here: a custom openWakeWord model trained on
// Meji's voice, run with onnxruntime on 16 kHz PCM frames. See docs/CONNECT.md, "Wake word".
// When it's in place, only segments where it fired (or inside the follow-up window) leave the phone.

export type WakeVerdict = 'wake' | 'no' | 'unknown';

export interface WakeWordDetector {
  readonly name: string;
  readonly onDevice: boolean;
  /** Look at a finished speech segment (16 kHz mono int16). */
  check(segment: Int16Array): Promise<WakeVerdict>;
}

export class TranscriptWakeWord implements WakeWordDetector {
  readonly name = 'transcript (brain checks for "Ash")';
  readonly onDevice = false;
  async check(): Promise<WakeVerdict> {
    return 'unknown';
  }
}

export function createWakeWord(): WakeWordDetector {
  return new TranscriptWakeWord();
}

/** Should this segment be sent to the brain? */
export function shouldUpload(verdict: WakeVerdict, inFollowUp: boolean, detector: WakeWordDetector): boolean {
  if (!detector.onDevice) return true; // transcript mode: the brain decides
  return verdict === 'wake' || inFollowUp;
}
