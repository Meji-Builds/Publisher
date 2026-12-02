// The confirm sheet: recipient and text, with Send / Edit / Cancel. Nothing sends without this.
import { useEffect, useState } from 'react';
import { Modal, Text, TextInput, View } from 'react-native';

import type { Action } from '../api';
import { colors, s } from '../theme';
import { Button } from './Button';

const TITLES: Record<string, string> = {
  send_sms: 'Send this text?',
  send_email: 'Send this email?',
  whatsapp: 'WhatsApp draft',
};

export function ConfirmSheet(props: {
  action: Action | null;
  onSend: (a: Action, edits: Record<string, string>) => void;
  onCancel: (a: Action) => void;
}) {
  const { action } = props;
  const [editing, setEditing] = useState(false);
  const [body, setBody] = useState('');
  const [subject, setSubject] = useState('');

  useEffect(() => {
    setEditing(false);
    setBody(action?.payload.body ?? '');
    setSubject(action?.payload.subject ?? '');
  }, [action?.id]);

  if (!action) return null;
  const p = action.payload;
  const to = [p.to_name, p.number, p.email && p.email !== p.to_name ? p.email : null].filter(Boolean).join(' · ');

  return (
    <Modal transparent animationType="slide" visible onRequestClose={() => props.onCancel(action)}>
      <View style={{ flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,0,0,0.55)' }}>
        <View style={[s.card, { borderColor: colors.accent, margin: 12, padding: 16 }]}>
          <Text style={s.h2}>{TITLES[action.kind] ?? action.kind}</Text>
          <Text style={s.muted}>To</Text>
          <Text style={[s.text, { fontWeight: '700', marginBottom: 6 }]}>{to}</Text>
          {!p.known && <Text style={[s.muted, { color: colors.warn }]}>Not in your contacts. Check the number.</Text>}
          {action.kind === 'send_email' && (
            <>
              <Text style={s.muted}>Subject</Text>
              <TextInput style={s.input} value={subject} onChangeText={setSubject} editable={editing} />
            </>
          )}
          <Text style={s.muted}>Message</Text>
          <TextInput
            style={[s.input, { minHeight: 90, textAlignVertical: 'top' }]}
            value={body}
            onChangeText={setBody}
            editable={editing}
            multiline
          />
          <View style={s.row}>
            <Button title="Cancel" onPress={() => props.onCancel(action)} />
            {!editing && <Button title="Edit" onPress={() => setEditing(true)} />}
            <Button
              primary
              title={action.kind === 'whatsapp' ? 'Open WhatsApp' : 'Send'}
              onPress={() => props.onSend(action, action.kind === 'send_email' ? { body, subject } : { body })}
            />
          </View>
        </View>
      </View>
    </Modal>
  );
}
