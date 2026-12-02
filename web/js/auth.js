import {
  S,
  UI
} from './state.js';
import {
  $,
  avatar,
  toast
} from './dom.js';
import {
  api
} from './api.js';
import {
  refresh
} from './conversations.js';
import {
  startRealtime,
  stopRealtime
} from './realtime.js';

function save() {
  if (!S.user) return;
  try {
    localStorage.setItem('chatbox:' + S.user.instance + ':' + S.user.id, JSON.stringify({
      pinned: S.pinned,
      seen: S.seen
    }));
  } catch {}
}

function load() {
  try {
    const v = JSON.parse(localStorage.getItem('chatbox:' + S.user.instance + ':' + S.user.id) || '{}');
    S.pinned = Array.isArray(v.pinned) ? v.pinned.filter(x => typeof x === 'string') : [];
    S.seen = v.seen && typeof v.seen === 'object' ? v.seen : {};
  } catch {
    S.pinned = [];
    S.seen = {};
  }
}

function setAuth(register) {
  S.register = register;
  $('login-tab').classList.toggle('active', !register);
  $('register-tab').classList.toggle('active', register);
  $('login-tab').setAttribute('aria-selected', String(!register));
  $('register-tab').setAttribute('aria-selected', String(register));
  $('auth-title').textContent = register ? 'Bắt đầu câu chuyện mới.' : 'Rất vui gặp lại bạn.';
  $('auth-subtitle').textContent = register ? 'Tạo tài khoản và kết nối với mọi người.' : 'Đăng nhập để tiếp tục những câu chuyện.';
  $('confirm-wrap').hidden = !register;
  $('signup-name-wrap').hidden = !register;
  $('signup-name').required = register;
  $('confirm-password').required = register;
  $('password').autocomplete = register ? 'new-password' : 'current-password';
  $('auth-submit').querySelector('span').textContent = register ? 'Tạo tài khoản' : 'Đăng nhập';
  $('auth-bottom').firstChild.textContent = register ? 'Đã có tài khoản? ' : 'Chưa có tài khoản? ';
  $('switch-auth').textContent = register ? 'Đăng nhập ngay' : 'Tạo tài khoản mới';
  $('auth-error').hidden = true;
}
async function enter(user) {
  S.user = user;
  load();
  S.target = '';
  S.rows = [];
  S.hasOlder = false;
  S.signature = '';
  S.generation++;
  S.filter = 'all';
  S.drafts = {};
  $('conversation-search').value = '';
  $('auth-view').hidden = true;
  $('chat-view').hidden = false;
  $('message-input').value = '';
  await refresh(true);
  startRealtime();
}

function resetAuth(message) {
  stopRealtime();
  S.user = null;
  S.data = null;
  S.target = '';
  S.generation++;
  S.signature = '';
  S.rows = [];
  S.drafts = {};
  UI.profileId = null;
  UI.groupInfo = null;
  $('chat-view').hidden = true;
  $('auth-view').hidden = false;
  $('chat-view').classList.remove('show-conversation');
  $('new-dialog').close();
  $('profile-dialog').close();
  $('info-panel').hidden = true;
  $('message-list').replaceChildren();
  $('conversation-list').replaceChildren();
  setAuth(false);
  if (message) {
    $('auth-error').textContent = message;
    $('auth-error').hidden = false;
  }
}

function bindAuth() {
  $('login-tab').onclick = () => setAuth(false);
  $('register-tab').onclick = () => setAuth(true);
  $('switch-auth').onclick = () => setAuth(!S.register);
  $('show-password').onclick = () => {
    const visible = $('password').type === 'password';
    $('password').type = visible ? 'text' : 'password';
    $('show-password').setAttribute('aria-label', visible ? 'Ẩn mật khẩu' : 'Hiện mật khẩu');
  };
  $('auth-form').onsubmit = async e => {
    e.preventDefault();
    if (S.busy) return;
    const username = $('username').value.trim(),
      password = $('password').value;
    if (S.register && password !== $('confirm-password').value) {
      $('auth-error').textContent = 'Hai mật khẩu chưa khớp.';
      $('auth-error').hidden = false;
      return;
    }
    if (S.register && !/^[A-Za-z0-9_]{3,20}$/.test(username)) {
      $('auth-error').textContent = 'Chỉ nhập tên đăng ký; server sẽ cấp tag ngẫu nhiên.';
      $('auth-error').hidden = false;
      return;
    }
    S.busy = true;
    $('auth-submit').disabled = true;
    $('auth-error').hidden = true;
    $('auth-submit').querySelector('span').textContent = 'Đang kết nối…';
    try {
      if (S.register) await api('/api/register', {
        username,
        password
      });
      const r = await api('/api/login', {
        username,
        password
      });
      if (S.register) {
        try {
          await api('/api/social', {
            action: 'edit_profile',
            display_name: $('signup-name').value.trim(),
            bio: ''
          });
        } catch (err) {
          toast('Đã tạo tài khoản. Bạn có thể sửa tên trong hồ sơ: ' + err.message);
        }
      }
      $('password').value = '';
      $('confirm-password').value = '';
      await enter(r.user);
    } catch (err) {
      $('auth-error').textContent = err.message;
      $('auth-error').hidden = false;
    } finally {
      S.busy = false;
      $('auth-submit').disabled = false;
      $('auth-submit').querySelector('span').textContent = S.register ? 'Tạo tài khoản' : 'Đăng nhập';
    }
  };
  $('logout').onclick = async () => {
    try {
      await api('/api/logout', {});
      resetAuth();
    } catch (e) {
      toast(e.message);
    }
  };
}
export {
  save,
  load,
  setAuth,
  enter,
  resetAuth,
  bindAuth
};
