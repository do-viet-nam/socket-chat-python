const errors = {
  AUTH_FAILED: 'Tên tài khoản hoặc mật khẩu chưa đúng.',
  USER_EXISTS: 'Tên tài khoản này đã được sử dụng. Hãy chọn tên khác hoặc đăng nhập.',
  INVALID_NAME: 'Tên cần 3–20 chữ không dấu, số hoặc dấu gạch dưới.',
  INVALID_PASSWORD: 'Mật khẩu cần từ 8 đến 128 ký tự.',
  REQUEST_TIMEOUT: 'Yêu cầu quá hạn. Kiểm tra tin nhắn hoặc trạng thái trước khi thử lại.',
  ROOM_LIMIT: 'Đã đạt giới hạn nhóm đang hoạt động.',
  FRIEND_REQUIRED: 'Cần chấp nhận kết bạn trước khi nhắn riêng.',
  GROUP_FORBIDDEN: 'Bạn không còn là thành viên của nhóm.',
  SENDER_MISMATCH: 'Phiên đăng nhập đã thay đổi. Hãy tải lại trang.',
  AUTH_RATE_LIMIT: 'Bạn thử quá nhanh. Vui lòng đợi một chút.',
  SERVER_FULL: 'Server đã đủ kết nối. Hãy thử lại sau.',
  SERVER_BUSY: 'Server đang bận. Bạn thử lại sau vài giây nhé.'
};
async function api(path, data) {
  const options = {
    credentials: 'same-origin',
    headers: {
      'X-Chatbox-Client': 'web'
    }
  };
  if (data !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error('Không đọc được phản hồi từ server.');
  }
  if (!response.ok) {
    const e = new Error(errors[result.error] || result.message || 'Có lỗi xảy ra.');
    e.code = result.error;
    e.status = response.status;
    throw e;
  }
  return result;
}
export {
  api
};
