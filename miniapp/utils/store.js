// 收藏：仅用本地缓存，无网络、无隐私采集。
const KEY = 'newsradar_saved_v1';

function all() {
  try {
    return wx.getStorageSync(KEY) || [];
  } catch (e) {
    return [];
  }
}

function has(id) {
  return all().indexOf(id) !== -1;
}

function toggle(id) {
  const list = all();
  const idx = list.indexOf(id);
  if (idx === -1) {
    list.unshift(id);
  } else {
    list.splice(idx, 1);
  }
  try {
    wx.setStorageSync(KEY, list);
  } catch (e) {
    // 存储不可用时静默降级为本次会话内不持久化
  }
  return idx === -1;
}

module.exports = { all, has, toggle };
