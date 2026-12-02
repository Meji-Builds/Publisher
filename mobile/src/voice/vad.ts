// Energy-based voice activity detection on 16-bit PCM.
// Cuts the microphone stream into speech segments with a little audio before and after,
// so short words like "Ash" at the start aren't clipped.

export type VadOptions = {
  sampleRate: number;
  frameMs?: number;       // analysis frame
  preRollMs?: number;     // audio kept from before speech started
  hangoverMs?: number;    // silence needed to end a segment
  minSpeechMs?: number;   // shorter bursts are discarded (clicks, bumps)
  maxSegmentMs?: number;  // force a cut on long monologues
  minRms?: number;        // absolute floor for "speech" energy
  ratio?: number;         // speech must be this many times louder than the noise floor
};

export class Vad {
  private o: Required<VadOptions>;
  private frameLen: number;
  private pending: Int16Array = new Int16Array(0);
  private preRoll: Int16Array[] = [];
  private segment: Int16Array[] = [];
  private speaking = false;
  private speechFrames = 0;
  private silentFrames = 0;
  private noiseFloor = 300;

  constructor(opts: VadOptions) {
    this.o = {
      frameMs: 30, preRollMs: 400, hangoverMs: 900, minSpeechMs: 250, maxSegmentMs: 15000,
      minRms: 450, ratio: 2.8, ...opts,
    };
    this.frameLen = Math.round((this.o.sampleRate * this.o.frameMs) / 1000);
  }

  get isSpeaking(): boolean {
    return this.speaking;
  }

  get level(): number {
    return this.noiseFloor;
  }

  /** Feed PCM. Returns any finished speech segments. */
  push(samples: Int16Array): Int16Array[] {
    const out: Int16Array[] = [];
    const buf = concat([this.pending, samples]);
    let i = 0;
    for (; i + this.frameLen <= buf.length; i += this.frameLen) {
      const seg = this.frame(buf.subarray(i, i + this.frameLen));
      if (seg) out.push(seg);
    }
    this.pending = buf.slice(i);
    return out;
  }

  /** Force-finish whatever is in progress (e.g. when listening stops). */
  flush(): Int16Array | null {
    if (!this.speaking) return null;
    return this.finish();
  }

  private frame(f: Int16Array): Int16Array | null {
    const level = rms(f);
    const threshold = Math.max(this.o.minRms, this.noiseFloor * this.o.ratio);
    const isSpeech = level >= threshold;
    const frame = f.slice();

    if (!this.speaking) {
      // Track background noise only while nobody is talking.
      this.noiseFloor = this.noiseFloor * 0.95 + level * 0.05;
      this.preRoll.push(frame);
      const maxPre = Math.ceil(this.o.preRollMs / this.o.frameMs);
      while (this.preRoll.length > maxPre) this.preRoll.shift();
      if (isSpeech) {
        this.speaking = true;
        this.segment = [...this.preRoll];
        this.preRoll = [];
        this.speechFrames = 1;
        this.silentFrames = 0;
      }
      return null;
    }

    this.segment.push(frame);
    if (isSpeech) {
      this.speechFrames += 1;
      this.silentFrames = 0;
    } else {
      this.silentFrames += 1;
    }
    const lengthMs = this.segment.length * this.o.frameMs;
    if (this.silentFrames * this.o.frameMs >= this.o.hangoverMs || lengthMs >= this.o.maxSegmentMs) {
      return this.finish();
    }
    return null;
  }

  private finish(): Int16Array | null {
    const enough = this.speechFrames * this.o.frameMs >= this.o.minSpeechMs;
    const seg = enough ? concat(this.segment) : null;
    this.speaking = false;
    this.segment = [];
    this.speechFrames = 0;
    this.silentFrames = 0;
    return seg;
  }
}

export function rms(f: Int16Array): number {
  let sum = 0;
  for (let i = 0; i < f.length; i++) sum += f[i] * f[i];
  return Math.sqrt(sum / Math.max(1, f.length));
}

export function concat(parts: Int16Array[]): Int16Array {
  const n = parts.reduce((a, p) => a + p.length, 0);
  const out = new Int16Array(n);
  let o = 0;
  for (const p of parts) {
    out.set(p, o);
    o += p.length;
  }
  return out;
}

/** Linear resample to the target rate (the brain expects 16 kHz). */
export function resample(input: Int16Array, from: number, to: number): Int16Array {
  if (from === to) return input;
  const ratio = from / to;
  const n = Math.floor(input.length / ratio);
  const out = new Int16Array(n);
  for (let i = 0; i < n; i++) {
    const x = i * ratio;
    const i0 = Math.floor(x);
    const i1 = Math.min(i0 + 1, input.length - 1);
    const t = x - i0;
    out[i] = Math.round(input[i0] * (1 - t) + input[i1] * t);
  }
  return out;
}

const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

/** Base64 of the raw little-endian bytes (no dependency on Buffer/btoa). */
export function pcmToBase64(pcm: Int16Array): string {
  const bytes = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength);
  let out = '';
  let i = 0;
  for (; i + 2 < bytes.length; i += 3) {
    const n = (bytes[i] << 16) | (bytes[i + 1] << 8) | bytes[i + 2];
    out += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] + B64[(n >> 6) & 63] + B64[n & 63];
  }
  const rest = bytes.length - i;
  if (rest === 1) {
    const n = bytes[i] << 16;
    out += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] + '==';
  } else if (rest === 2) {
    const n = (bytes[i] << 16) | (bytes[i + 1] << 8);
    out += B64[(n >> 18) & 63] + B64[(n >> 12) & 63] + B64[(n >> 6) & 63] + '=';
  }
  return out;
}
