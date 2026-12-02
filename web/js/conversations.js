import {
  S,
  UI
} from './state.js';
import {
  $,
  el,
  icon,
  avatar,
  toast
} from './dom.js';
import {
  api
} from './api.js';
import {
  save,
  resetAuth
} from './auth.js';
import {
  openProfile,
  showInfo,
  renderPeople,
  refreshGroup
} from './social.js';

function conversations() {
  return [...(S.data?.conversations || [])].sort((a, b) => (b.last_id || 0) - (a.last_id || 0) || a.name.localeCompare(b.name));
}

function unread(c) {
  return c.last_id > (S.seen[c.key] || 0) && c.sender_id !== S.user?.id;
}

function shortTime(value) {
  if (!value) return '';
  const d = new Date(value),
    now = new Date();
  if (d.toDateString() === now.toDateString()) return d.toLocaleTimeString('vi-VN', {
    hour: '2-digit',
    minute: '2-digit'
  });
  return d.toLocaleDateString('vi-VN', {
    day: '2-digit',
    month: '2-digit'
  });
}

function renderSidebar() {
  const items = conversations();
  $('conversation-count').textContent = items.length;
  $('online-count').textContent = S.data.people.filter(p => p.online).length + ' bạn bè đang online';
  $('unread-dot').hidden = !items.some(unread);
  const query = $('conversation-search').value.trim().toLocaleLowerCase('vi');
  const visible = items.filter(c => (S.filter !== 'groups' || c.group) && (S.filter !== 'unread' || unread(c)) && (c.name + ' ' + (c.handle || '')).toLocaleLowerCase('vi').includes(query));
  const fragment = document.createDocumentFragment();
  for (const c of visible) {
    const b = el('div', 'conversation-item' + (S.target === c.key ? ' selected' : '') + (unread(c) ? ' unread' : ''));
    b.setAttribute('aria-current', String(S.target === c.key));
    const a = el('button');
    a.type = 'button';
    avatar(a, c.name, c.group, c.online);
    a.setAttribute('aria-label', 'Thông tin ' + c.name);
    a.onclick = e => {
      e.stopPropagation();
      if (c.group) {
        select(c.key).then(() => {
          if (S.target === c.key) showInfo();
        });
      } else openProfile(c.user_id);
    };
    const body = el('button', 'conversation-copy');
    body.type = 'button';
    body.setAttribute('aria-label', 'Mở trò chuyện ' + c.name);
    body.onclick = () => select(c.key);
    const line = el('div', 'conversation-line');
    line.append(el('strong', '', c.name), el('time', '', shortTime(c.timestamp)));
    const sub = el('div', 'conversation-preview');
    const prefix = c.last_id ? (c.sender_id === S.user.id ? 'Bạn: ' : c.group ? c.sender + ': ' : '') : '';
    sub.append(el('p', '', prefix + c.preview));
    if (unread(c)) sub.append(el('span', 'new-dot'));
    body.append(line, sub);
    b.append(a, body);
    fragment.append(b);
  }
  if (!visible.length) fragment.append(el('p', 'list-empty', S.filter === 'unread' ? 'Bạn đã xem hết tin mới. ✨' : query ? 'Không tìm thấy cuộc trò chuyện.' : 'Chưa có cuộc trò chuyện. Nhấn biểu tượng viết để bắt đầu.'));
  $('conversation-list').replaceChildren(fragment);
}

function current() {
  return conversations().find(c => c.key === S.target) || {
    key: '',
    name: 'Không gian của bạn',
    group: false,
    online: false
  };
}

function renderHeader() {
  const c = current();
  avatar($('peer-avatar'), c.name, c.group, c.online);
  $('peer-name').textContent = c.key ? c.name : 'Chọn một cuộc trò chuyện';
  $('peer-status').textContent = !c.key ? 'Kết bạn để bắt đầu trò chuyện' : c.group ? c.members + ' thành viên · Nhóm riêng' : 'ID ' + c.key + ' · ' + (c.online ? 'Đang hoạt động' : 'Offline');
  $('message-input').placeholder = c.key ? 'Nhắn tin cho ' + c.name + '…' : 'Chọn bạn bè hoặc nhóm để nhắn tin';
  $('composer-status').textContent = c.key && !c.group && !c.online ? 'Người này đang offline. Tin nhắn sẽ được lưu để họ đọc khi quay lại.' : '';
  updateComposer();
}

function renderMessages(force = false) {
  const query = $('message-search').value.trim().toLocaleLowerCase('vi');
  const key = JSON.stringify([S.target, S.rows, query]);
  if (key === S.signature && !force) return;
  S.signature = key;
  const container = $('message-list');
  const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 100;
  const previousTop = container.scrollTop;
  const c = current();
  const frag = document.createDocumentFragment();
  if (!c.key) {
    const empty = el('div', 'conversation-intro');
    empty.append(el('h3', '', 'Chuyện của bạn. Không gian của bạn.'), el('p', '', 'Chọn Bạn bè & lời mời để kết nối bằng ID #12345, hoặc mở một nhóm riêng.'));
    container.replaceChildren(empty);
    $('history-note').textContent = '';
    return;
  }
  const intro = el('div', 'conversation-intro');
  const a = el('span');
  avatar(a, c.name, c.group);
  intro.append(a, el('h3', '', c.name), el('p', '', c.group ? 'Nơi mọi ý tưởng được chia sẻ. Bắt đầu câu chuyện cùng mọi người.' : 'Những câu chuyện hay bắt đầu từ một lời chào.'));
  frag.append(intro);
  let previousDate = '';
  const rows = S.rows.filter(r => !query || r.content.toLocaleLowerCase('vi').includes(query));
  for (const m of rows) {
    const date = new Date(m.timestamp);
    const dateKey = date.toLocaleDateString('vi-VN');
    if (dateKey !== previousDate) {
      frag.append(el('div', 'date-divider', date.toDateString() === new Date().toDateString() ? 'HÔM NAY' : dateKey));
      previousDate = dateKey;
    }
    const mine = m.sender_id === S.user.id;
    const row = el('div', 'message-row' + (mine ? ' mine' : ''));
    if (!mine) {
      const av = el('button');
      av.type = 'button';
      av.setAttribute('aria-label', 'Hồ sơ ' + m.sender);
      avatar(av, m.sender);
      av.onclick = () => openProfile(m.sender_id);
      row.append(av);
    }
    const stack = el('div', 'message-stack');
    if (c.group && !mine) stack.append(el('div', 'message-author', m.sender));
    stack.append(el('div', 'bubble', m.content));
    const meta = el('div', 'message-meta', date.toLocaleTimeString('vi-VN', {
      hour: '2-digit',
      minute: '2-digit'
    }));
    if (mine) {
      const check = icon('check');
      check.setAttribute('aria-label', 'Đã lưu');
      meta.append(check);
    }
    stack.append(meta);
    row.append(stack);
    frag.append(row);
  }
  if (query && !rows.length) frag.append(el('p', 'no-results', 'Không có tin phù hợp trong các tin đã tải.'));
  else if (!rows.length) frag.append(el('div', 'date-divider', 'CÂU CHUYỆN BẮT ĐẦU TỪ ĐÂY'));
  container.replaceChildren(frag);
  if (force || nearBottom) container.scrollTop = container.scrollHeight;
  else container.scrollTop = previousTop;
  $('history-note').textContent = S.rows.length ? S.rows.length + ' tin đã tải' : 'Chưa có tin nhắn';
}
async function refresh(force = false) {
  if (!S.user) return;
  if (S.polling) {
    UI.pendingRefresh = true;
    return;
  }
  const gen = S.generation,
    target = S.target;
  const last = S.rows.at(-1)?.id;
  S.polling = true;
  UI.pendingRefresh = false;
  try {
    const cursor = last ? '&after_id=' + last : '';
    const r = await api('/api/state?target=' + encodeURIComponent(target) + cursor);
    if (gen !== S.generation || target !== S.target) return;
    S.data = r;
    S.user = r.user;
    if (r.target !== target) {
      S.target = r.target;
      S.rows = [];
      S.hasOlder = false;
      S.signature = '';
      $('info-panel').hidden = true;
      UI.groupInfo = null;
    } else {
      if (!last) S.hasOlder = r.messages.length === 50;
      mergeMessages(r.messages);
      // Cursor catch-up prevents gaps if more than 50 messages arrive between updates.
      if (last && r.messages.length === 50) UI.pendingRefresh = true;
    }
    if (S.rows.length) {
      S.seen[S.target] = S.rows.at(-1).id;
      save();
    }
    $('my-name').textContent = r.user.display_name;
    $('my-handle').textContent = 'ID #' + r.user.tag;
    avatar($('my-avatar'), r.user.display_name);
    const n = r.requests.filter(p => p.relationship === 'incoming').length;
    $('request-count').textContent = n;
    $('request-count').hidden = !n;
    renderSidebar();
    renderHeader();
    renderMessages(force);
    updateHistoryButton();
    if ($('new-dialog').open && ['people', 'requests'].includes(S.dialogTab)) renderPeople();
    if (!$('info-panel').hidden) await refreshGroup();
  } catch (e) {
    if (gen !== S.generation) return;
    if (e.status === 401) resetAuth('Phiên kết nối đã kết thúc. Hãy đăng nhập lại.');
    else if (force) toast(e.message);
  } finally {
    S.polling = false;
    if (UI.pendingRefresh && S.user) {
      UI.pendingRefresh = false;
      setTimeout(() => refresh(), 0);
    }
  }
}

function mergeMessages(rows) {
  const byId = new Map(S.rows.map(m => [m.id, m]));
  for (const m of rows) byId.set(m.id, m);
  S.rows = [...byId.values()].sort((a, b) => a.id - b.id);
}

function updateHistoryButton() {
  $('load-older').hidden = !S.target || !S.hasOlder;
  $('load-older').disabled = S.loadingOlder;
  $('load-older').textContent = S.loadingOlder ? 'Đang tải…' : 'Tải tin nhắn cũ hơn';
}

async function loadOlder() {
  if (S.loadingOlder || !S.target || !S.rows.length) return;
  const gen = S.generation,
    target = S.target,
    before = S.rows[0].id;
  S.loadingOlder = true;
  updateHistoryButton();
  try {
    const r = await api('/api/history?target=' + encodeURIComponent(target) + '&before_id=' + before);
    if (gen !== S.generation || target !== S.target) return;
    const area = $('message-list'),
      height = area.scrollHeight,
      top = area.scrollTop;
    mergeMessages(r.messages);
    S.hasOlder = r.has_more;
    renderMessages();
    area.scrollTop = top + area.scrollHeight - height;
  } catch (e) {
    toast(e.message);
  } finally {
    S.loadingOlder = false;
    updateHistoryButton();
  }
}

async function select(target) {
  if (UI.selecting || !S.user) return;
  UI.selecting = true;
  S.drafts[S.target] = $('message-input').value;
  try {
    const r = await api('/api/select', {
      target
    });
    S.target = r.target;
    $('info-panel').hidden = true;
    UI.groupInfo = null;
    S.generation++;
    S.signature = '';
    S.rows = [];
    S.hasOlder = false;
    if (!S.pinned.includes(S.target)) S.pinned.push(S.target);
    save();
    $('message-input').value = S.drafts[S.target] || '';
    $('message-search').value = '';
    $('message-search-wrap').hidden = true;
    $('new-dialog').close();
    $('chat-view').classList.add('show-conversation');
    renderSidebar();
    renderHeader();
    $('message-list').replaceChildren(el('p', 'no-results', 'Đang mở cuộc trò chuyện…'));
    while (S.polling) await new Promise(resolve => setTimeout(resolve, 30));
    await refresh(true);
    $('message-input').focus();
  } catch (e) {
    if ($('new-dialog').open) {
      $('dialog-error').textContent = e.message;
      $('dialog-error').hidden = false;
    } else toast(e.message);
  } finally {
    UI.selecting = false;
  }
}

function updateComposer() {
  const value = $('message-input').value,
    c = current();
  $('message-input').disabled = !c.key;
  $('send-button').disabled = S.busy || !S.user || !c.key || !value.trim();
  $('character-count').hidden = value.length < 400;
  $('character-count').textContent = value.length + '/500';
}

function bindConversations() {
  $('message-input').oninput = updateComposer;
  $('message-input').onkeydown = e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!$('send-button').disabled) $('message-form').requestSubmit();
    }
  };
  $('message-form').onsubmit = async e => {
    e.preventDefault();
    if (S.busy || !S.user) return;
    const text = $('message-input').value;
    if (!text.trim()) return;
    const target = S.target;
    S.busy = true;
    updateComposer();
    try {
      await api('/api/send', {
        target,
        content: text
      });
      S.drafts[target] = '';
      if (S.target === target) $('message-input').value = '';
      while (S.polling) await new Promise(r => setTimeout(r, 30));
      await refresh(true);
    } catch (err) {
      toast(err.message);
    } finally {
      S.busy = false;
      updateComposer();
      $('message-input').focus();
    }
  };
  $('conversation-search').oninput = renderSidebar;
  for (const b of document.querySelectorAll('[data-filter]')) b.onclick = () => {
    S.filter = b.dataset.filter;
    for (const t of document.querySelectorAll('[data-filter]')) {
      t.classList.toggle('active', t === b);
      t.setAttribute('aria-pressed', String(t === b));
    }
    renderSidebar();
  };
  $('back-to-list').onclick = () => $('chat-view').classList.remove('show-conversation');
  $('show-info').onclick = showInfo;
  $('peer-avatar').onclick = showInfo;
  $('my-avatar').onclick = () => openProfile(S.user.id);
  $('close-info').onclick = () => {
    $('info-panel').hidden = true;
    UI.groupInfo = null;
  };
  $('search-messages').onclick = () => {
    $('message-search-wrap').hidden = !$('message-search-wrap').hidden;
    if (!$('message-search-wrap').hidden) $('message-search').focus();
    else {
      $('message-search').value = '';
      renderMessages();
    }
  };
  $('close-message-search').onclick = () => {
    $('message-search-wrap').hidden = true;
    $('message-search').value = '';
    renderMessages();
  };
  $('message-search').oninput = () => renderMessages(true);
  $('load-older').onclick = loadOlder;
}
export {
  conversations,
  unread,
  shortTime,
  renderSidebar,
  current,
  renderHeader,
  renderMessages,
  refresh,
  select,
  updateComposer,
  loadOlder,
  bindConversations
};
