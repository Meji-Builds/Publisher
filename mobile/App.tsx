import * as SecureStore from 'expo-secure-store';
import * as Speech from 'expo-speech';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AppState, Pressable, SafeAreaView, Text, View } from 'react-native';

import { Action, Api, Notification, Reply } from './src/api';
import { reportActivity } from './src/background';
import { ConfirmSheet } from './src/components/ConfirmSheet';
import { PromisesScreen } from './src/components/PromisesScreen';
import { SettingsScreen } from './src/components/SettingsScreen';
import { FeedItem, TalkScreen } from './src/components/TalkScreen';
import { VaultScreen } from './src/components/VaultScreen';
import { Config, loadConfig, SESSION_ID } from './src/config';
import { isMine, runDeviceAction } from './src/deviceActions';
import { registerPush, setupNotifications, showLocal } from './src/notify';
import { colors, s } from './src/theme';
import { useEvents } from './src/useEvents';
import { usePassive } from './src/voice/usePassive';
import { useTalk } from './src/voice/useTalk';

type Tab = 'talk' | 'promises' | 'vault' | 'settings';
const FOLLOW_UP_MS = 8000;
let seq = 0;
const nid = () => `${Date.now()}-${seq++}`;

export default function App() {
  const [config, setConfig] = useState<Config | null>(null);
  const [ready, setReady] = useState(false);
  const [tab, setTab] = useState<Tab>('talk');
  const [feed, setFeed] = useState<FeedItem[]>([]);
  const [queue, setQueue] = useState<Action[]>([]);
  const [busy, setBusy] = useState(false);
  const [passive, setPassive] = useState(false);
  const [vaultQuery, setVaultQuery] = useState('');
  const lastReply = useRef(0);
  const lastNote = useRef(0);

  const api = useMemo(() => (config ? new Api(config.url, config.token) : null), [config]);

  const add = useCallback((item: FeedItem) => setFeed((f) => [...f.slice(-200), item]), []);
  const sys = useCallback((text: string) => add({ id: nid(), type: 'sys', text }), [add]);

  // ------------------------------------------------------------ startup
  useEffect(() => {
    (async () => {
      const c = await loadConfig();
      setConfig(c);
      lastNote.current = Number((await SecureStore.getItemAsync('ash.lastNote')) ?? 0);
      setReady(true);
      if (!c) setTab('settings');
      await setupNotifications().catch(() => false);
    })();
  }, []);

  // ------------------------------------------------------------ replies & actions
  const handleAction = useCallback(
    async (a: Action) => {
      if (!api) return;
      if (a.kind === 'vault_unlock') {
        if (a.status === 'pending') {
          setVaultQuery(a.payload.query ?? '');
          setTab('vault');
        }
        return;
      }
      if (a.status === 'pending') {
        setQueue((q) => (q.some((x) => x.id === a.id) ? q : [...q, a]));
        return;
      }
      setQueue((q) => q.filter((x) => x.id !== a.id));
      if (a.status === 'confirmed' && isMine(a)) {
        const msg = await runDeviceAction(api, a);
        if (msg) sys(msg);
      } else if (a.status === 'done' && a.kind === 'send_email') sys('Email sent.');
      else if (a.status === 'failed') sys(`Not sent: ${a.result ?? 'failed'}`);
    },
    [api, sys],
  );

  const showReply = useCallback(
    (r: Reply, speak: boolean) => {
      lastReply.current = Date.now();
      add({ id: nid(), type: 'ash', text: r.text, meta: r.interim_cloud ? 'interim cloud' : undefined });
      if (speak) Speech.speak(r.text, { language: 'en-GB', rate: 1.0 });
      r.actions.forEach(handleAction);
    },
    [add, handleAction],
  );

  const onNotification = useCallback(
    async (n: Notification) => {
      if (n.id <= lastNote.current) return;
      lastNote.current = n.id;
      SecureStore.setItemAsync('ash.lastNote', String(n.id));
      add({ id: `n${n.id}`, type: 'note', title: n.title, text: n.body, ref: n.ref });
      if (AppState.currentState !== 'active' || tab !== 'talk') await showLocal(n);
    },
    [add, tab],
  );

  const connected = useEvents(api, { onNotification, onAction: handleAction });

  // Catch up on anything missed while disconnected.
  useEffect(() => {
    if (!api || !connected) return;
    (async () => {
      try {
        (await api.notifications(lastNote.current)).forEach(onNotification);
        (await api.pendingActions()).forEach(handleAction);
        await registerPush(api);
      } catch {}
    })();
  }, [api, connected]);

  // Phone activity for "is Meji free?", every minute while the app is alive.
  useEffect(() => {
    if (!api) return;
    const t = setInterval(() => reportActivity(api).catch(() => {}), 60_000);
    reportActivity(api).catch(() => {});
    return () => clearInterval(t);
  }, [api]);

  // ------------------------------------------------------------ talking
  const sendText = useCallback(
    async (text: string) => {
      if (!api) return setTab('settings');
      add({ id: nid(), type: 'me', text });
      setBusy(true);
      try {
        showReply(await api.chat(text, SESSION_ID), false);
      } catch (e: any) {
        sys(`Couldn't reach ASH: ${e?.message ?? e}`);
      } finally {
        setBusy(false);
      }
    },
    [api, add, showReply, sys],
  );

  const onClip = useCallback(
    async (uri: string) => {
      if (!api) return;
      setBusy(true);
      try {
        const out = await api.audioFile(uri, SESSION_ID, 'active');
        if (out.heard) add({ id: nid(), type: 'me', text: out.heard, meta: 'voice' });
        if (out.reply) showReply(out.reply, true);
      } catch (e: any) {
        sys(`Voice failed: ${e?.message ?? e}`);
      } finally {
        setBusy(false);
      }
    },
    [api, add, showReply, sys],
  );

  const talk = useTalk(onClip);

  const passiveInfo = usePassive({
    enabled: passive && !!api && !talk.recording,
    inFollowUp: () => Date.now() - lastReply.current < FOLLOW_UP_MS,
    onSegment: async (seg) => {
      if (!api) return;
      try {
        const out = await api.audioPcm(seg.pcmB64, seg.sampleRate, SESSION_ID, seg.wake);
        if (out.replied && out.reply) {
          add({ id: nid(), type: 'me', text: out.heard, meta: 'heard' });
          showReply(out.reply, false);
          if (AppState.currentState !== 'active') {
            await showLocal({ id: 0, ts: Date.now() / 1000, kind: 'reply', title: 'ASH', body: out.reply.text, ref: null });
          }
        }
      } catch (e: any) {
        sys(`Passive upload failed: ${e?.message ?? e}`);
      }
    },
  });

  const onTalk = async () => {
    try {
      if (talk.recording) await talk.stop();
      else {
        Speech.stop();
        await talk.start();
      }
    } catch (e: any) {
      sys(String(e?.message ?? e));
    }
  };

  const onNoteAction = async (ref: string, what: 'done' | 'snooze') => {
    if (!api) return;
    const id = ref.replace('record:', '');
    try {
      if (what === 'done') await api.setCommitment(id, 'done');
      else await api.snooze(id, 1);
      sys(what === 'done' ? 'Marked done.' : 'Snoozed for an hour.');
    } catch (e: any) {
      sys(String(e?.message ?? e));
    }
  };

  // ------------------------------------------------------------ confirm sheet
  const current = queue[0] ?? null;
  const onSend = async (a: Action, edits: Record<string, string>) => {
    if (!api) return;
    setQueue((q) => q.filter((x) => x.id !== a.id));
    try {
      handleAction(await api.confirm(a.id, edits));
    } catch (e: any) {
      sys(`Couldn't send: ${e?.message ?? e}`);
    }
  };
  const onCancel = async (a: Action) => {
    setQueue((q) => q.filter((x) => x.id !== a.id));
    await api?.cancel(a.id).catch(() => {});
    sys('Cancelled. Nothing was sent.');
  };

  if (!ready) return <View style={s.screen} />;

  return (
    <SafeAreaView style={s.screen}>
      <StatusBar style="light" />
      <View style={{ flexDirection: 'row', alignItems: 'center', padding: 16, borderBottomWidth: 1, borderColor: colors.line }}>
        <Text style={{ color: colors.text, fontSize: 20, fontWeight: '700', letterSpacing: 4 }}>ASH</Text>
      </View>

      <View style={{ flex: 1 }}>
        {tab === 'talk' && (
          <TalkScreen
            feed={feed}
            connected={connected}
            passive={passive}
            onPassive={setPassive}
            passiveInfo={passiveInfo}
            recording={talk.recording}
            seconds={talk.seconds}
            busy={busy}
            onTalk={onTalk}
            onSend={sendText}
            onNoteAction={onNoteAction}
          />
        )}
        {tab === 'promises' && api && <PromisesScreen api={api} />}
        {tab === 'vault' && api && <VaultScreen key={vaultQuery} api={api} initialQuery={vaultQuery} />}
        {tab === 'settings' && <SettingsScreen config={config} api={api} onSaved={(c) => { setConfig(c); setTab('talk'); }} />}
        {tab !== 'talk' && tab !== 'settings' && !api && (
          <Text style={[s.muted, { padding: 16 }]}>Connect to the brain in Settings first.</Text>
        )}
      </View>

      <View style={{ flexDirection: 'row', borderTopWidth: 1, borderColor: colors.line }}>
        {(['talk', 'promises', 'vault', 'settings'] as Tab[]).map((t) => (
          <Pressable key={t} onPress={() => setTab(t)} style={{ flex: 1, paddingVertical: 14, alignItems: 'center' }}>
            <Text style={{ color: tab === t ? colors.accent : colors.muted, fontWeight: '600', textTransform: 'capitalize' }}>
              {t}
            </Text>
          </Pressable>
        ))}
      </View>

      <ConfirmSheet action={current} onSend={onSend} onCancel={onCancel} />
    </SafeAreaView>
  );
}
