import { useEffect, useState } from 'react';
import { ScrollView, Text, TextInput, View } from 'react-native';

import { Api } from '../api';
import { openUsageAccess, syncContacts, usageAccessGranted } from '../background';
import { Config, markVaultSet, saveConfig, saveVaultSecret } from '../config';
import { colors, s } from '../theme';
import { biometricsReady } from '../vault';
import { Button } from './Button';

export function SettingsScreen(props: { config: Config | null; api: Api | null; onSaved: (c: Config) => void }) {
  const [url, setUrl] = useState(props.config?.url ?? '');
  const [token, setToken] = useState(props.config?.token ?? '');
  const [vaultSecret, setVaultSecret] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [status, setStatus] = useState<any>(null);

  useEffect(() => {
    props.api?.status().then(setStatus).catch(() => setStatus(null));
  }, [props.api]);

  const say = (m: string) => setMsg(m);

  const save = async () => {
    try {
      const c = { url, token };
      await new Api(c.url, c.token).status();
      await saveConfig(c);
      props.onSaved(c);
      say('Connected.');
    } catch (e: any) {
      say(`Couldn't connect: ${e?.message ?? e}`);
    }
  };

  const saveVault = async () => {
    const problem = await biometricsReady();
    if (problem) return say(problem);
    try {
      await saveVaultSecret(vaultSecret);
      await markVaultSet();
      setVaultSecret('');
      say('Vault secret saved behind your fingerprint.');
    } catch (e: any) {
      say(`Not saved: ${e?.message ?? e}`);
    }
  };

  return (
    <ScrollView style={{ padding: 16 }} keyboardShouldPersistTaps="handled">
      <Text style={s.h2}>Brain</Text>
      <Text style={s.muted}>Tailscale address of the brain, e.g. https://ash.your-tailnet.ts.net</Text>
      <TextInput style={s.input} value={url} onChangeText={setUrl} autoCapitalize="none" autoCorrect={false}
        placeholder="https://…" placeholderTextColor={colors.muted} />
      <Text style={s.muted}>API token (ASH_API_TOKEN)</Text>
      <TextInput style={s.input} value={token} onChangeText={setToken} autoCapitalize="none" secureTextEntry />
      <View style={s.row}>
        <Button primary title="Save & test" onPress={save} />
      </View>

      <Text style={[s.h2, { marginTop: 20 }]}>Vault</Text>
      <Text style={s.muted}>Paste ASH_VAULT_DEVICE_SECRET once. It's stored so only your fingerprint/PIN can read it.</Text>
      <TextInput style={s.input} value={vaultSecret} onChangeText={setVaultSecret} autoCapitalize="none"
        secureTextEntry placeholder="vault secret" placeholderTextColor={colors.muted} />
      <View style={s.row}>
        <Button title="Save vault secret" onPress={saveVault} disabled={!vaultSecret} />
      </View>

      <Text style={[s.h2, { marginTop: 20 }]}>Phone access</Text>
      <Text style={s.muted}>
        Usage access lets ASH tell when you're idly browsing (a good moment for a nudge) vs. busy.
        {usageAccessGranted() ? ' Granted.' : ' Not granted.'}
      </Text>
      <View style={s.row}>
        <Button title="Usage access" onPress={openUsageAccess} />
        <Button
          title="Sync contacts"
          disabled={!props.api}
          onPress={async () => {
            try {
              say(`Synced ${await syncContacts(props.api!)} contacts.`);
            } catch (e: any) {
              say(String(e?.message ?? e));
            }
          }}
        />
      </View>

      {msg && <Text style={[s.text, { marginTop: 14, color: colors.accent }]}>{msg}</Text>}

      {status && (
        <View style={[s.card, { marginTop: 20 }]}>
          <Text style={s.h2}>Status</Text>
          <Text style={s.muted}>
            Groq: {status.backends.groq ? (status.backends.groq.available ? 'up' : 'down') : 'off'} · Ollama:{' '}
            {status.backends.ollama ? 'on' : 'off'} · interim cloud: {String(status.backends.interim_cloud)}
          </Text>
          <Text style={s.muted}>
            Memory: {Object.entries(status.memory).map(([k, v]) => `${k} ${v}`).join(', ')}
          </Text>
          <Text style={s.muted}>
            Search: {status.integrations.brave ? 'on' : 'off'} · Gmail: {status.integrations.gmail ? 'on' : 'off'} ·
            Vault unlock: {status.integrations.vault_unlock ? 'on' : 'off'}
          </Text>
          <Text style={s.muted}>Cloud exceptions (24h): {status.interim_exceptions_24h}</Text>
        </View>
      )}
    </ScrollView>
  );
}
