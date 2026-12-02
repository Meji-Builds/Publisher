// Live connection to the brain: notifications, confirm-sheet actions and replies.
import { useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';

import type { Action, Api, Notification, Reply } from './api';

type Handlers = {
  onNotification: (n: Notification) => void;
  onAction: (a: Action) => void;
  onReply?: (r: Reply) => void;
};

export function useEvents(api: Api | null, handlers: Handlers) {
  const [connected, setConnected] = useState(false);
  const h = useRef(handlers);
  h.current = handlers;

  useEffect(() => {
    if (!api) return;
    let ws: WebSocket | null = null;
    let retry = 1000;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(api.wsUrl);
      ws.onopen = () => {
        retry = 1000;
        setConnected(true);
      };
      ws.onmessage = (m) => {
        try {
          const ev = JSON.parse(String(m.data));
          if (ev.type === 'notification') h.current.onNotification(ev.notification);
          else if (ev.type === 'action' || ev.type === 'device_action') h.current.onAction(ev.action);
          else if (ev.type === 'reply') h.current.onReply?.(ev.reply);
        } catch {}
      };
      ws.onclose = () => {
        setConnected(false);
        if (closed) return;
        timer = setTimeout(connect, retry);
        retry = Math.min(retry * 2, 30000);
      };
      ws.onerror = () => ws?.close();
    };
    connect();

    // Reconnect promptly when the app comes back to the foreground.
    const sub = AppState.addEventListener('change', (s) => {
      if (s === 'active' && ws && ws.readyState !== WebSocket.OPEN && ws.readyState !== WebSocket.CONNECTING) {
        if (timer) clearTimeout(timer);
        retry = 1000;
        connect();
      }
    });

    return () => {
      closed = true;
      sub.remove();
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [api]);

  return connected;
}
