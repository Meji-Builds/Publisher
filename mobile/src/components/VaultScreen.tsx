import { useState } from 'react';
import { ScrollView, Text, TextInput, View } from 'react-native';

import type { Api, VaultItem } from '../api';
import { colors, s } from '../theme';
import { openVault } from '../vault';
import { Button } from './Button';

export function VaultScreen({ api, initialQuery = '' }: { api: Api; initialQuery?: string }) {
  const [query, setQuery] = useState(initialQuery);
  const [items, setItems] = useState<VaultItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const unlock = async () => {
    setBusy(true);
    setError(null);
    try {
      setItems(await openVault(api, query));
    } catch (e: any) {
      setItems(null);
      setError(String(e?.message ?? e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <ScrollView style={{ padding: 16 }}>
      <Text style={s.h2}>Vault</Text>
      <Text style={s.muted}>
        Private things and other people's confidences. Never spoken, never in reminders. Each unlock needs your
        fingerprint or PIN and works once.
      </Text>
      <TextInput
        style={[s.input, { marginTop: 12 }]}
        placeholder="What are you looking for? (blank = latest)"
        placeholderTextColor={colors.muted}
        value={query}
        onChangeText={setQuery}
      />
      <View style={s.row}>
        {items && <Button title="Lock" onPress={() => setItems(null)} />}
        <Button primary title={busy ? 'Unlocking…' : 'Unlock'} onPress={unlock} disabled={busy} />
      </View>
      {error && <Text style={[s.muted, { color: colors.danger, marginTop: 10 }]}>{error}</Text>}
      {items && items.length === 0 && <Text style={[s.muted, { marginTop: 12 }]}>Nothing matched.</Text>}
      {items?.map((v) => (
        <View key={v.id} style={[s.card, { marginTop: 10 }]}>
          <Text style={s.text}>{v.text}</Text>
          <Text style={s.muted}>
            {v.said_by ? `from ${v.said_by} · ` : ''}
            {new Date(v.created * 1000).toLocaleDateString()}
          </Text>
        </View>
      ))}
    </ScrollView>
  );
}
