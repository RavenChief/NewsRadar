// 工作流状态：20 选题 → 5 短名单 → 1 深评。仅本地缓存，无网络、无隐私采集。
const SHORT_KEY = 'newsradar_shortlist_v1';
const FINAL_KEY = 'newsradar_final_v1';

function get(key) {
  try {
    return wx.getStorageSync(key) || null;
  } catch (e) {
    return null;
  }
}

function set(key, value) {
  try {
    wx.setStorageSync(key, value);
  } catch (e) {
    // 存储不可用时静默降级为本次会话内不持久化
  }
}

function shortlist() {
  const v = get(SHORT_KEY);
  return Array.isArray(v) ? v : [];
}

function setShortlist(ids) {
  set(SHORT_KEY, ids.slice(0, 5));
}

function clearShortlist() {
  set(SHORT_KEY, []);
  set(FINAL_KEY, null);
}

function finalId() {
  return get(FINAL_KEY);
}

function setFinalId(id) {
  set(FINAL_KEY, id);
}

module.exports = {
  shortlist,
  setShortlist,
  clearShortlist,
  finalId,
  setFinalId
};
