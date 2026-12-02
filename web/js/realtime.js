import {
  S,
  UI
} from './state.js';
import {
  $
} from './dom.js';
import {
  refresh
} from './conversations.js';

export function stopRealtime() {
  clearTimeout(UI.retry);
  UI.retry = null;
  const socket = UI.ws;
  UI.ws = null;
  if (socket) socket.close();
}

export function startRealtime() {
  stopRealtime();
  if (!S.user) return;
  const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
  UI.ws = socket;
  socket.onopen = () => {
    if (UI.ws !== socket) return;
    UI.retryDelay = 500;
    $('connection-pill').classList.remove('error');
    $('connection-pill').lastChild.textContent = ' Trực tuyến';
    refresh();
  };
  socket.onmessage = event => {
    if (UI.ws !== socket) return;
    try {
      if (JSON.parse(event.data).type === 'refresh') refresh();
    } catch {}
  };
  socket.onclose = () => {
    if (UI.ws !== socket || !S.user) return;
    UI.ws = null;
    $('connection-pill').classList.add('error');
    $('connection-pill').lastChild.textContent = ' Đang kết nối lại';
    // Fetch once on disconnect to detect an expired login; no periodic polling.
    refresh();
    UI.retry = setTimeout(() => {
      if (S.user) startRealtime();
    }, UI.retryDelay);
    UI.retryDelay = Math.min(UI.retryDelay * 2, 10000);
  };
}
