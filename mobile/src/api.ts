// Brain API client. Every call carries the bearer token; the brain is only reachable over Tailscale.

export type Action = {
  id: string;
  kind: 'send_sms' | 'send_email' | 'whatsapp' | 'vault_unlock';
  status: 'pending' | 'confirmed' | 'cancelled' | 'done' | 'failed';
  payload: Record<string, any>;
  session: string | null;
  result: string | null;
  created: number;
};

export type Reply = {
  text: string;
  session: string;
  mood: string;
  actions: Action[];
  speak: boolean;
  backend: string | null;
  interim_cloud: boolean;
  tools_used: string[];
};

export type HeardResult = {
  heard: string;
  replied: boolean;
  reason?: string;
  reply?: Reply;
  stt?: string;
};

export type Notification = { id: number; ts: number; kind: string; title: string; body: string; ref: string | null };

export type MemoryRecord = {
  id: string;
  kind: string;
  text: string;
  data: Record<string, any>;
  due_ts: number | null;
  status: string | null;
};

export type VaultItem = { id: string; text: string; said_by: string; created: number };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export class Api {
  constructor(public baseUrl: string, private token: string) {
    this.baseUrl = baseUrl.replace(/\/+$/, '');
  }

  get wsUrl(): string {
    return `${this.baseUrl.replace(/^http/, 'ws')}/ws?token=${encodeURIComponent(this.token)}`;
  }

  async request<T>(path: string, init: { method?: string; json?: unknown; form?: FormData } = {}): Promise<T> {
    const headers: Record<string, string> = { Authorization: `Bearer ${this.token}` };
    let body: any;
    if (init.json !== undefined) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(init.json);
    } else if (init.form) {
      body = init.form;
    }
    const res = await fetch(this.baseUrl + path, { method: init.method ?? (body ? 'POST' : 'GET'), headers, body });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        detail = (await res.json()).detail ?? detail;
      } catch {}
      throw new ApiError(res.status, String(detail));
    }
    return (await res.json()) as T;
  }

  health() {
    return this.request<{ ok: boolean }>('/health');
  }
  status() {
    return this.request<any>('/status');
  }
  chat(text: string, sessionId: string) {
    return this.request<Reply>('/chat', { json: { text, session_id: sessionId, speak: false } });
  }
  audioFile(uri: string, sessionId: string, mode: 'active' | 'passive' = 'active') {
    const form = new FormData();
    form.append('file', { uri, name: 'speech.m4a', type: 'audio/m4a' } as any);
    form.append('mode', mode);
    form.append('session_id', sessionId);
    return this.request<HeardResult>('/audio', { form });
  }
  audioPcm(pcmB64: string, sampleRate: number, sessionId: string, wake: boolean) {
    return this.request<HeardResult>('/audio/pcm', {
      json: { pcm_b64: pcmB64, sample_rate: sampleRate, mode: 'passive', session_id: sessionId, wake },
    });
  }
  notifications(after: number) {
    return this.request<Notification[]>(`/notifications?after=${after}`);
  }
  pendingActions() {
    return this.request<Action[]>('/actions/pending');
  }
  confirm(id: string, edits?: Record<string, string>) {
    return this.request<Action>(`/actions/${id}/confirm`, { json: { edits: edits ?? null } });
  }
  cancel(id: string) {
    return this.request<Action>(`/actions/${id}/cancel`, { method: 'POST' });
  }
  report(id: string, ok: boolean, detail = '') {
    return this.request<Action>(`/actions/${id}/report`, { json: { ok, detail } });
  }
  commitments() {
    return this.request<MemoryRecord[]>('/memory/commitment?status=open');
  }
  setCommitment(id: string, status: 'done' | 'cancelled') {
    return this.request<MemoryRecord>(`/commitments/${id}/status/${status}`, { method: 'POST' });
  }
  snooze(id: string, hours: number) {
    return this.request<MemoryRecord>(`/commitments/${id}/snooze?hours=${hours}`, { method: 'POST' });
  }
  reviewList() {
    return this.request<MemoryRecord[]>('/review');
  }
  review(id: string, keep: boolean) {
    return this.request<any>(`/review/${id}`, { json: { keep } });
  }
  activity(a: { screen_on: boolean; in_call: boolean; idle: boolean }) {
    return this.request<{ free: boolean; why: string }>('/activity', { json: a });
  }
  registerDevice(pushToken: string) {
    return this.request('/devices', { json: { push_token: pushToken, platform: 'android' } });
  }
  syncContacts(contacts: { name: string; phones: string[]; emails: string[] }[]) {
    return this.request<{ synced: number }>('/contacts', { json: contacts });
  }
  vaultChallenge() {
    return this.request<{ challenge: string }>('/vault/challenge', { method: 'POST' });
  }
  vaultUnlock(challenge: string, proof: string) {
    return this.request<{ token: string }>('/vault/unlock', { json: { challenge, proof } });
  }
  vaultQuery(token: string, query: string) {
    return this.request<VaultItem[]>('/vault/query', { json: { token, query } });
  }
}
