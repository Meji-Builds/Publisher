import { useEffect, useRef, useState } from 'react';
import { FlatList, Pressable, Switch, Text, TextInput, View } from 'react-native';

import { colors, s } from '../theme';

export type FeedItem =
  | { id: string; type: 'me' | 'ash' | 'sys'; text: string; meta?: string }
  | { id: string; type: 'note'; title: string; text: string; ref: string | null };

export function TalkScreen(props: {
  feed: FeedItem[];
  connected: boolean;
  passive: boolean;
  onPassive: (on: boolean) => void;
  passiveInfo: { listening: boolean; speaking: boolean; error: string | null; detector: string; onDevice: boolean };
  recording: boolean;
  seconds: number;
  busy: boolean;
  onTalk: () => void;
  onSend: (text: string) => void;
  onNoteAction: (ref: string, what: 'done' | 'snooze') => void;
}) {
  const [text, setText] = useState('');
  const list = useRef<FlatList<FeedItem>>(null);

  useEffect(() => {
    setTimeout(() => list.current?.scrollToEnd({ animated: true }), 50);
  }, [props.feed.length]);

  const pi = props.passiveInfo;

  return (
    <View style={{ flex: 1 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 8, gap: 10 }}>
        <View style={{ width: 9, height: 9, borderRadius: 5, backgroundColor: props.connected ? colors.ok : colors.danger }} />
        <Text style={s.muted}>{props.connected ? 'Connected' : 'Offline'}</Text>
        <View style={{ flex: 1 }} />
        <Text style={s.muted}>Passive</Text>
        <Switch
          value={props.passive}
          onValueChange={props.onPassive}
          trackColor={{ true: colors.accentDark, false: colors.line }}
          thumbColor={props.passive ? colors.accent : colors.muted}
        />
      </View>

      {props.passive && (
        <View style={[s.card, { marginHorizontal: 16, borderColor: pi.onDevice ? colors.line : colors.warn }]}>
          <Text style={s.text}>
            {pi.error ? `Mic problem: ${pi.error}` : pi.speaking ? 'Hearing speech…' : pi.listening ? 'Listening' : 'Starting…'}
          </Text>
          {!pi.onDevice && (
            <Text style={[s.muted, { color: colors.warn }]}>
              No on-device wake word yet: speech is sent to the brain (and Groq) to check for "Ash". Test with your own
              voice only.
            </Text>
          )}
        </View>
      )}

      <FlatList
        ref={list}
        style={{ flex: 1, paddingHorizontal: 16 }}
        data={props.feed}
        keyExtractor={(i) => i.id}
        renderItem={({ item }) => <FeedRow item={item} onNoteAction={props.onNoteAction} />}
      />

      <View style={{ borderTopWidth: 1, borderColor: colors.line, padding: 12, alignItems: 'center', gap: 10 }}>
        <View style={{ flexDirection: 'row', gap: 8, width: '100%' }}>
          <TextInput
            style={[s.input, { flex: 1, marginBottom: 0 }]}
            placeholder="Type to ASH…"
            placeholderTextColor={colors.muted}
            value={text}
            onChangeText={setText}
            onSubmitEditing={() => {
              if (text.trim()) props.onSend(text.trim());
              setText('');
            }}
            returnKeyType="send"
          />
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={props.recording ? 'Stop and send' : 'Tap to talk'}
          onPress={props.onTalk}
          disabled={props.busy}
          style={{
            width: 84,
            height: 84,
            borderRadius: 42,
            borderWidth: 2,
            alignItems: 'center',
            justifyContent: 'center',
            opacity: props.busy ? 0.6 : 1,
            backgroundColor: props.recording ? colors.danger : colors.accentDark,
            borderColor: props.recording ? '#f08a87' : colors.accent,
          }}
        >
          <Text style={{ color: colors.text, fontSize: 12, textAlign: 'center' }}>
            {props.busy ? 'Thinking…' : props.recording ? `${props.seconds}s\nTap to send` : 'Tap to\ntalk'}
          </Text>
        </Pressable>
      </View>
    </View>
  );
}

function FeedRow({ item, onNoteAction }: { item: FeedItem; onNoteAction: (ref: string, w: 'done' | 'snooze') => void }) {
  if (item.type === 'note') {
    return (
      <View style={[s.card, { borderColor: colors.accent }]}>
        <Text style={{ color: colors.accent, fontWeight: '700' }}>{item.title}</Text>
        <Text style={s.text}>{item.text}</Text>
        {item.ref?.startsWith('record:') && (
          <View style={s.row}>
            <Pressable style={s.btn} onPress={() => onNoteAction(item.ref!, 'snooze')}>
              <Text style={s.btnText}>Snooze 1h</Text>
            </Pressable>
            <Pressable style={[s.btn, s.btnPrimary]} onPress={() => onNoteAction(item.ref!, 'done')}>
              <Text style={s.btnText}>Done</Text>
            </Pressable>
          </View>
        )}
      </View>
    );
  }
  const align = item.type === 'me' ? 'flex-end' : item.type === 'ash' ? 'flex-start' : 'center';
  return (
    <View
      style={[
        s.card,
        { alignSelf: align, maxWidth: item.type === 'sys' ? '100%' : '88%' },
        item.type === 'me' && { backgroundColor: colors.panel2 },
        item.type === 'sys' && { backgroundColor: 'transparent', borderWidth: 0 },
      ]}
    >
      <Text style={item.type === 'sys' ? s.muted : s.text}>{item.text}</Text>
      {item.meta ? <Text style={[s.muted, { marginTop: 4 }]}>{item.meta}</Text> : null}
    </View>
  );
}
