const S = {
  user: null,
  data: null,
  target: '',
  filter: 'all',
  register: false,
  busy: false,
  polling: false,
  generation: 0,
  rows: [],
  signature: '',
  pinned: [],
  seen: {},
  drafts: {},
  dialogTab: 'people'
};
const UI = {
  timer: null,
  toastTimer: null,
  profileId: null,
  groupInfo: null,
  socialBusy: false,
  profileRequest: 0,
  selecting: false,
  ws: null,
  retry: null,
  retryDelay: 500,
  pendingRefresh: false
};
S.hasOlder = false;
S.loadingOlder = false;
export {
  S,
  UI
};
