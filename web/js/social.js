import {
  S,
  UI
} from './state.js';
import {
  $,
  el,
  avatar,
  button,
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
  current,
  select,
  refresh
} from './conversations.js';

function dialogTab(tab) {
  S.dialogTab = tab;
  for (const k of ['people', 'requests', 'find', 'groups']) {
    $(k + '-section').hidden = k !== tab;
    $(k + '-tab').classList.toggle('active', k === tab);
  }
  $('dialog-error').hidden = true;
  renderPeople();
  if (tab === 'groups') renderGroupChoices();
}

function openDialog(tab = 'people') {
  if (!S.data) return;
  dialogTab(tab);
  $('new-dialog').showModal();
  if (tab === 'find') $('find-handle').focus();
}

function renderPeople() {
  if (!S.data) return;
  const q = $('people-search').value.trim().toLowerCase();
  const frag = document.createDocumentFragment();
  for (const p of S.data.people.filter(p => (p.handle + ' ' + p.display_name).toLowerCase().includes(q))) {
    const row = personRow(p);
    const b = button('Nhắn tin', () => {
      select('#' + p.tag);
    });
    row.append(b);
    frag.append(row);
  }
  if (!frag.childNodes.length) frag.append(el('p', 'list-empty', 'Chưa có bạn bè phù hợp. Chọn Kết bạn để tìm theo mã tài khoản.'));
  $('people-list').replaceChildren(frag);
  for (const direction of ['incoming', 'outgoing']) {
    const list = $(direction + '-list'),
      f = document.createDocumentFragment();
    for (const p of S.data.requests.filter(p => p.relationship === direction)) {
      const row = personRow(p),
        actions = el('div', 'action-row');
      if (direction === 'incoming') {
        actions.append(button('Đồng ý', () => friendAction('friend_accept', p.id)), button('Từ chối', () => friendAction('friend_reject', p.id), 'quiet-btn'));
      } else actions.append(button('Hủy lời mời', () => friendAction('friend_cancel', p.id), 'quiet-btn'));
      row.append(actions);
      f.append(row);
    }
    if (!f.childNodes.length) f.append(el('p', 'list-empty', 'Không có lời mời.'));
    list.replaceChildren(f);
  }
}

function personRow(p) {
  const row = el('div', 'social-person');
  const a = button('', () => openProfile(p.id), 'avatar');
  a.setAttribute('aria-label', 'Hồ sơ ' + p.handle);
  avatar(a, p.display_name, false, p.online);
  const name = button('', () => openProfile(p.id), 'person-name');
  name.append(el('strong', '', p.display_name), el('small', '', '#' + p.tag));
  row.append(a, name);
  return row;
}
async function settle() {
  while (S.polling) await new Promise(r => setTimeout(r, 30));
  if (S.user) await refresh(true);
}
async function mutate(data, errorId = 'dialog-error') {
  if (UI.socialBusy) return null;
  UI.socialBusy = true;
  const gen = S.generation;
  const err = $(errorId);
  if (err) err.hidden = true;
  try {
    const r = await api('/api/social', data);
    if (gen !== S.generation) return null;
    await settle();
    return r;
  } catch (e) {
    if (e.status === 401) resetAuth('Phiên đăng nhập hết hạn.');
    else if (err) {
      err.textContent = e.message;
      err.hidden = false;
    } else toast(e.message);
    return null;
  } finally {
    UI.socialBusy = false;
  }
}
async function friendAction(action, id) {
  const r = await mutate({
    action,
    user_id: id
  }, $('profile-dialog').open ? 'profile-error' : 'dialog-error');
  if (!r) return;
  toast(action === 'friend_accept' ? 'Đã trở thành bạn bè.' : action === 'friend_request' ? 'Đã gửi lời mời kết bạn.' : 'Đã cập nhật lời mời.');
  if ($('profile-dialog').open && UI.profileId === id) await openProfile(id);
  $('find-result').replaceChildren();
}
const relationText = {
  self: 'Đây là tài khoản của bạn',
  none: 'Chưa kết bạn',
  incoming: 'Người này đã gửi lời mời cho bạn',
  outgoing: 'Đang chờ người này đồng ý',
  friends: 'Bạn bè'
};
async function openProfile(id) {
  if (!Number.isInteger(id) || !S.user) return;
  const gen = S.generation,
    request = ++UI.profileRequest;
  try {
    const p = await api('/api/info?user_id=' + id);
    if (gen !== S.generation || request !== UI.profileRequest) return;
    UI.profileId = id;
    avatar($('profile-avatar'), p.display_name, false, false, 'jumbo');
    $('profile-name').textContent = p.display_name;
    $('profile-handle').textContent = 'ID #' + p.tag;
    $('profile-bio').textContent = p.bio || 'Chưa có giới thiệu.';
    $('profile-created').textContent = 'Tham gia ngày ' + new Date(p.created_at).toLocaleDateString('vi-VN');
    $('profile-relation').textContent = relationText[p.relationship];
    $('profile-error').hidden = true;
    const own = p.id === S.user.id;
    $('profile-form').hidden = !own;
    if (own) {
      $('display-name').value = p.display_name;
      $('bio').value = p.bio;
    }
    const actions = $('profile-actions');
    actions.replaceChildren();
    if (p.relationship === 'none') actions.append(button('Gửi lời mời kết bạn', () => friendAction('friend_request', p.id)));
    if (p.relationship === 'outgoing') actions.append(button('Hủy lời mời', () => friendAction('friend_cancel', p.id)));
    if (p.relationship === 'incoming') actions.append(button('Đồng ý kết bạn', () => friendAction('friend_accept', p.id)), button('Từ chối', () => friendAction('friend_reject', p.id), 'quiet-btn'));
    if (p.relationship === 'friends') actions.append(button('Nhắn tin', () => {
      $('profile-dialog').close();
      $('new-dialog').close();
      select('#' + p.tag);
    }));
    if (!$('profile-dialog').open) $('profile-dialog').showModal();
  } catch (e) {
    toast(e.message);
  }
}

function renderGroupChoices() {
  if (!S.data) return;
  const f = document.createDocumentFragment();
  for (const p of S.data.people) {
    const label = el('label', 'member-choice'),
      check = document.createElement('input');
    check.type = 'checkbox';
    check.value = p.id;
    label.append(check, el('span', '', p.display_name + ' · #' + p.tag));
    f.append(label);
  }
  if (!f.childNodes.length) f.append(el('p', 'list-empty', 'Bạn cần kết bạn với ít nhất một người để tạo nhóm.'));
  $('group-friends').replaceChildren(f);
  const g = document.createDocumentFragment();
  for (const room of S.data.rooms) {
    g.append(button(room.title + ' · ' + room.members + ' thành viên', () => select(room.key), 'person-option'));
  }
  if (!g.childNodes.length) g.append(el('p', 'list-empty', 'Bạn chưa tham gia nhóm nào.'));
  $('group-list').replaceChildren(g);
}
async function showInfo() {
  const c = current();
  if (!c.key) return;
  if (!c.group) {
    await openProfile(c.user_id);
    return;
  }
  $('info-panel').hidden = false;
  $('leave-confirm').hidden = true;
  await refreshGroup();
}
async function refreshGroup() {
  const target = S.target,
    gen = S.generation;
  if (!target.startsWith('@')) return;
  try {
    const g = await api('/api/info?target=' + encodeURIComponent(target));
    if (gen !== S.generation || target !== S.target || $('info-panel').hidden) return;
    UI.groupInfo = g;
    avatar($('info-avatar'), g.name, true, false, 'jumbo');
    $('info-name').textContent = g.name;
    $('info-status').textContent = g.count + ' thành viên · Nhóm riêng';
    const list = document.createDocumentFragment();
    for (const p of g.members) {
      const row = personRow(p);
      if (p.id === g.owner_id) row.append(el('small', 'owner-badge', 'Chủ nhóm'));
      list.append(row);
    }
    $('member-list').replaceChildren(list);
    const select = $('add-member-select'),
      value = select.value;
    select.replaceChildren();
    const placeholder = el('option', '', 'Chọn một người bạn');
    placeholder.value = '';
    select.append(placeholder);
    for (const p of S.data.people.filter(p => !g.members.some(m => m.id === p.id))) {
      const o = el('option', '', p.display_name + ' · #' + p.tag);
      o.value = p.id;
      select.append(o);
    }
    select.value = [...select.options].some(o => o.value === value) ? value : '';
    $('add-member-form').hidden = select.options.length === 1;
  } catch (e) {
    if (gen === S.generation && target === S.target) {
      $('info-panel').hidden = true;
      UI.groupInfo = null;
      toast(e.message);
    }
  }
}

function bindSocial() {
  $('new-chat').onclick = () => openDialog();
  $('friends-button').onclick = () => openDialog(S.data?.requests.some(p => p.relationship === 'incoming') ? 'requests' : 'people');
  $('create-group').onclick = () => openDialog('groups');
  $('close-dialog').onclick = () => $('new-dialog').close();
  for (const k of ['people', 'requests', 'find', 'groups']) $(k + '-tab').onclick = () => dialogTab(k);
  $('people-search').oninput = renderPeople;
  $('group-form').onsubmit = async e => {
    e.preventDefault();
    if (UI.socialBusy) return;
    const ids = [...document.querySelectorAll('#group-friends input:checked')].map(n => Number(n.value));
    const r = await mutate({
      action: 'group_create',
      name: $('group-name').value.trim(),
      member_ids: ids
    }, 'dialog-error');
    if (r) {
      $('group-name').value = '';
      await select(r.key);
    }
  };
  $('close-profile').onclick = () => {
    $('profile-dialog').close();
    UI.profileId = null;
    UI.profileRequest++;
  };
  $('profile-form').onsubmit = async e => {
    e.preventDefault();
    const r = await mutate({
      action: 'edit_profile',
      display_name: $('display-name').value,
      bio: $('bio').value
    }, 'profile-error');
    if (r) {
      await openProfile(S.user.id);
      toast('Đã lưu hồ sơ.');
    }
  };
  $('find-form').onsubmit = async e => {
    e.preventDefault();
    if (UI.socialBusy) return;
    const r = await mutate({
      action: 'find',
      handle: $('find-handle').value.trim()
    });
    if (r) {
      const row = personRow(r);
      row.append(button(r.relationship === 'none' ? 'Kết bạn' : 'Xem hồ sơ', () => openProfile(r.id)));
      $('find-result').replaceChildren(row);
    }
  };
  $('add-member-form').onsubmit = async e => {
    e.preventDefault();
    if (!UI.groupInfo) return;
    const r = await mutate({
      action: 'group_add',
      target: UI.groupInfo.key,
      user_id: Number($('add-member-select').value)
    }, null);
    if (r) {
      await refreshGroup();
      toast('Đã thêm thành viên.');
    }
  };
  $('leave-group').onclick = () => $('leave-confirm').hidden = false;
  $('cancel-leave').onclick = () => $('leave-confirm').hidden = true;
  $('confirm-leave').onclick = async () => {
    if (!UI.groupInfo) return;
    const key = UI.groupInfo.key;
    const r = await mutate({
      action: 'group_leave',
      target: key
    }, null);
    if (r) {
      $('info-panel').hidden = true;
      UI.groupInfo = null;
      delete S.drafts[key];
      S.pinned = S.pinned.filter(k => k !== key);
      save();
      $('chat-view').classList.remove('show-conversation');
      toast('Bạn đã rời nhóm.');
    }
  };
}
export {
  dialogTab,
  openDialog,
  renderPeople,
  personRow,
  settle,
  mutate,
  friendAction,
  openProfile,
  renderGroupChoices,
  showInfo,
  refreshGroup,
  bindSocial
};
