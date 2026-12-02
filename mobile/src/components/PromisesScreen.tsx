import { useCallback, useEffect, useState } from 'react';
import { FlatList, RefreshControl, Text, View } from 'react-native';

import type { Api, MemoryRecord } from '../api';
import { colors, s } from '../theme';
import { Button } from './Button';

export function PromisesScreen({ api }: { api: Api }) {
  const [items, setItems] = useState<MemoryRecord[]>([]);
  const [review, setReview] = useState<MemoryRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [c, r] = await Promise.all([api.commitments(), api.reviewList()]);
      setItems(c);
      setReview(r);
      setError(null);
    } catch (e: any) {
      setError(String(e?.message ?? e));
    } finally {
      setLoading(false);
    }
  }, [api]);

  useEffect(() => {
    load();
  }, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    try {
      await fn();
    } finally {
      load();
    }
  };

  return (
    <FlatList
      style={{ padding: 16 }}
      data={items}
      keyExtractor={(r) => r.id}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} tintColor={colors.accent} />}
      ListHeaderComponent={
        <View>
          {error && <Text style={[s.muted, { color: colors.danger }]}>{error}</Text>}
          {review.length > 0 && (
            <View style={[s.card, { borderColor: colors.warn }]}>
              <Text style={s.h2}>People to review</Text>
              <Text style={s.muted}>Not mentioned in 90 days. Keep or drop; unreviewed ones are deleted.</Text>
              {review.map((p) => (
                <View key={p.id} style={{ marginTop: 8 }}>
                  <Text style={s.text}>{p.text}</Text>
                  <View style={s.row}>
                    <Button title="Drop" onPress={() => act(() => api.review(p.id, false))} />
                    <Button primary title="Keep" onPress={() => act(() => api.review(p.id, true))} />
                  </View>
                </View>
              ))}
            </View>
          )}
          <Text style={s.h2}>Open promises</Text>
          {!loading && items.length === 0 && <Text style={s.muted}>Nothing open. Enjoy it.</Text>}
        </View>
      }
      renderItem={({ item }) => (
        <View style={s.card}>
          <Text style={s.text}>{item.text}</Text>
          <View style={s.row}>
            <Button title="Drop" onPress={() => act(() => api.setCommitment(item.id, 'cancelled'))} />
            <Button title="+1 day" onPress={() => act(() => api.snooze(item.id, 24))} />
            <Button primary title="Done" onPress={() => act(() => api.setCommitment(item.id, 'done'))} />
          </View>
        </View>
      )}
    />
  );
}
