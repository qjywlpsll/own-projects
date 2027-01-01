/* ORION 语音输入 AudioWorklet
 * 把麦克风 Float32 采样重采样为 16kHz、单声道、int16，按 20ms（320 采样 = 640 字节）
 * 打包成 { pcm: ArrayBuffer, rms } 通过 port 发给主线程，再由 WebSocket 发送到 /api/ai/voice/ws。
 * rms 用于界面音量条与"麦克风是否有声音"自检。
 */
class OrionVoicePcmProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    this.targetRate = opts.targetRate || 16000;
    this.ratio = sampleRate / this.targetRate; // e.g. 48000 / 16000 = 3
    this.chunkSamples = Math.max(1, Math.round(this.targetRate * 0.02)); // 20ms
    this.out = new Int16Array(this.chunkSamples);
    this.outIdx = 0;
    this.acc = 0;
    this.accN = 0;
    this.accPos = 0;
    this.sqSum = 0;
    this.sqN = 0;
  }

  pushSample(v) {
    let x = Number.isFinite(v) ? v : 0;
    if (x > 1) x = 1; else if (x < -1) x = -1;
    this.sqSum += x * x;
    this.sqN += 1;
    this.out[this.outIdx++] = x < 0 ? Math.round(x * 32768) : Math.round(x * 32767);
    if (this.outIdx >= this.chunkSamples) {
      const buf = this.out.buffer.slice(0);
      const rms = this.sqN ? Math.sqrt(this.sqSum / this.sqN) : 0;
      this.port.postMessage({ pcm: buf, rms: rms }, [buf]);
      this.out = new Int16Array(this.chunkSamples);
      this.outIdx = 0;
      this.sqSum = 0;
      this.sqN = 0;
    }
  }

  process(inputs) {
    const input = inputs[0];
    const ch = input && input[0];
    if (!ch || !ch.length) return true;
    // 流式平均重采样：48k→16k 时每 3 个采样取均值；16k→16k 时 1:1 直通。
    for (let i = 0; i < ch.length; i++) {
      this.acc += ch[i];
      this.accN += 1;
      this.accPos += 1;
      if (this.accPos >= this.ratio) {
        this.pushSample(this.acc / this.accN);
        this.accPos -= this.ratio;
        this.acc = 0;
        this.accN = 0;
      }
    }
    return true;
  }
}

registerProcessor('orion-voice-pcm', OrionVoicePcmProcessor);
