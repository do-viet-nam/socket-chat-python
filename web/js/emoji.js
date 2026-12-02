import {
  S
} from './state.js';
import {
  $,
  el
} from './dom.js';
import {
  updateComposer,
  refresh
} from './conversations.js';
export function bindEmoji() {
  for (const emoji of ['😊', '❤️', '👍', '✨', '😂', '🎉', '🙌', '🤔', '🔥', '💜', '👋', '🥰']) {
    const b = el('button', '', emoji);
    b.type = 'button';
    b.setAttribute('aria-label', 'Thêm ' + emoji);
    b.onclick = () => {
      const t = $('message-input');
      if (t.value.length + emoji.length > 500) return;
      const start = t.selectionStart,
        end = t.selectionEnd;
      t.value = t.value.slice(0, start) + emoji + t.value.slice(end);
      t.focus();
      t.setSelectionRange(start + emoji.length, start + emoji.length);
      $('emoji-picker').hidden = true;
      updateComposer();
    };
    $('emoji-picker').append(b);
  }
  $('emoji-button').onclick = () => $('emoji-picker').hidden = !$('emoji-picker').hidden;
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      $('emoji-picker').hidden = true;
      $('info-panel').hidden = true;
    }
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && S.user) refresh();
  });
}
