// Entry point: bind each screen once, then restore the existing web session.
import {
  api
} from './js/api.js';
import {
  $
} from './js/dom.js';
import {
  bindAuth,
  enter
} from './js/auth.js';
import {
  bindConversations
} from './js/conversations.js';
import {
  bindSocial
} from './js/social.js';
import {
  bindEmoji
} from './js/emoji.js';
bindAuth();
bindConversations();
bindSocial();
bindEmoji();
try {
  const state = await api('/api/state');
  await enter(state.user);
} catch (e) {
  if (e.status !== 401) {
    $('auth-error').textContent = 'Chưa kết nối được ứng dụng. Hãy chạy web_app.py rồi tải lại trang.';
    $('auth-error').hidden = false;
  }
}
