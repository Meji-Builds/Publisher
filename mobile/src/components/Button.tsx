import { Pressable, Text } from 'react-native';

import { s } from '../theme';

export function Button(props: { title: string; onPress: () => void; primary?: boolean; disabled?: boolean }) {
  return (
    <Pressable
      accessibilityRole="button"
      disabled={props.disabled}
      onPress={props.onPress}
      style={({ pressed }) => [s.btn, props.primary && s.btnPrimary, { opacity: pressed || props.disabled ? 0.6 : 1 }]}
    >
      <Text style={s.btnText}>{props.title}</Text>
    </Pressable>
  );
}
