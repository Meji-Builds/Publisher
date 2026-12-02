import { StyleSheet } from 'react-native';

export const colors = {
  bg: '#0e1116',
  panel: '#161b22',
  panel2: '#1d2630',
  line: '#262d36',
  text: '#e6e9ee',
  muted: '#8b95a3',
  accent: '#4fb3bf',
  accentDark: '#2b6f78',
  danger: '#d9534f',
  ok: '#5cb85c',
  warn: '#c9a227',
};

export const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg },
  card: {
    backgroundColor: colors.panel,
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 14,
    padding: 12,
    marginBottom: 10,
  },
  text: { color: colors.text, fontSize: 16, lineHeight: 22 },
  muted: { color: colors.muted, fontSize: 13 },
  h2: { color: colors.text, fontSize: 18, fontWeight: '700', marginBottom: 8 },
  input: {
    color: colors.text,
    backgroundColor: colors.bg,
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 10,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 16,
    marginTop: 4,
    marginBottom: 10,
  },
  row: { flexDirection: 'row', gap: 8, justifyContent: 'flex-end', flexWrap: 'wrap', marginTop: 8 },
  btn: {
    backgroundColor: colors.panel2,
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 10,
    paddingHorizontal: 14,
    paddingVertical: 9,
  },
  btnPrimary: { backgroundColor: colors.accentDark, borderColor: colors.accent },
  btnText: { color: colors.text, fontSize: 15, fontWeight: '600' },
});
