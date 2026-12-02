// Run: node --experimental-strip-types scripts/vad.test.ts
import assert from 'node:assert/strict';
import { pcmToBase64, resample, Vad } from '../src/voice/vad.ts';

const rate = 16000;
const tone = (ms: number, amp: number) =>
  Int16Array.from({ length: (rate * ms) / 1000 }, (_, i) => Math.round(amp * Math.sin((2 * Math.PI * 220 * i) / rate)));
const noise = (ms: number, amp: number) =>
  Int16Array.from({ length: (rate * ms) / 1000 }, () => Math.round((Math.random() * 2 - 1) * amp));

const vad = new Vad({ sampleRate: rate });
const segs: Int16Array[] = [];
// 1s background noise, 1.2s speech, 1.5s noise, a 60ms click, 1s noise, 0.8s speech, 1.5s noise
for (const chunk of [noise(1000, 80), tone(1200, 6000), noise(1500, 80), tone(60, 8000), noise(1000, 80),
  tone(800, 5000), noise(1500, 80)]) {
  for (let i = 0; i < chunk.length; i += 1024) segs.push(...vad.push(chunk.subarray(i, i + 1024)));
}
assert.equal(segs.length, 2, `expected 2 speech segments, got ${segs.length}`);
const secs = segs.map((s) => s.length / rate);
assert.ok(secs[0] > 1.2 && secs[0] < 2.8, `segment 1 length ${secs[0]}`);
assert.ok(secs[1] > 0.8 && secs[1] < 2.4, `segment 2 length ${secs[1]}`);

assert.equal(resample(new Int16Array(48000), 48000, 16000).length, 16000);
const pcm = Int16Array.from([0, 1, -1, 32767, -32768, 12345, 7]);
for (let n = 1; n <= pcm.length; n++) {
  const sub = pcm.slice(0, n);
  assert.equal(pcmToBase64(sub), Buffer.from(sub.buffer).toString('base64'));
}
console.log('vad ok', secs.map((s) => s.toFixed(2)));
