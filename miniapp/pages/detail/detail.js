const NEWS = require('../../data/news.js');
const ALL = require('../../data/all.js');
const CH = require('../../data/channels.js');
const HOT = require('../../data/hot.js');
const store = require('../../utils/store.js');
const fresh = require('../../utils/freshness.js');

/**
 * 详情页需要能打开三类条目：
 *   - 首页热点（c…，收录部分）
 *   - 频道条目（c…，含未收录，来自 all.js）
 *   - 今日最热（c…）
 * 统一按原始 id 索引，避免三套数据 id 体系不一致导致跳转失效。
 */
function buildIndex() {
  const map = {};
  (ALL.items || []).forEach(function (n) { map[n.id] = n; });
  NEWS.items.forEach(function (n) { map[n.id] = n; });
  (HOT.items || []).forEach(function (n) {
    if (!map[n.id]) {
      map[n.id] = n;
    } else if (n.image && !map[n.id].image) {
      // 图片只挂在热20 条目上；详情页从 all/news 取到的是同一 id 的无图版本
      map[n.id].image = n.image;
    }
  });
  ((CH.tech && CH.tech.heads) || []).forEach(function (n) { if (!map[n.id]) map[n.id] = n; });
  ((CH.geo && CH.geo.heads) || []).forEach(function (n) { if (!map[n.id]) map[n.id] = n; });
  (((CH.geo || {}).asia || {}).heads || []).forEach(function (n) { if (!map[n.id]) map[n.id] = n; });
  return map;
}

const INDEX = buildIndex();

/** 把 links / sources 统一成可渲染的链接卡片列表 */
function buildLinks(item) {
  var out = [];
  var seen = {};
  (item.links || []).forEach(function (l) {
    if (l && l.url && !seen[l.url]) {
      seen[l.url] = 1;
      out.push({ url: l.url, title: l.title || '', source: l.source || '' });
    }
  });
  if (!out.length && item.url) {
    out.push({
      url: item.url,
      title: item.titleEn || item.title || '',
      source: (item.sources || [])[0] || ''
    });
  }
  // 未覆盖到的信源补占位，避免多源语义丢失
  (item.sources || []).forEach(function (s) {
    var hit = out.some(function (o) { return o.source === s; });
    if (!hit) out.push({ url: '', title: '', source: s });
  });
  return out;
}

Page({
  data: { item: null, saved: false, links: [], primaryUrl: '' },

  onLoad(options) {
    const item = INDEX[options.id];
    if (!item) {
      wx.showToast({ title: '条目不存在', icon: 'none' });
      return;
    }
    const f = fresh.freshness(item);
    const links = buildLinks(item);
    const first = links.filter(function (l) { return l.url; })[0];
    this.setData({
      item: Object.assign({}, item, { freshLabel: f.label, freshLevel: f.level }),
      links: links,
      primaryUrl: first ? first.url : '',
      saved: store.has(item.id)
    });
    wx.setNavigationBarTitle({ title: item.category || '热点详情' });
  },

  toggleSave() {
    const added = store.toggle(this.data.item.id);
    this.setData({ saved: added });
    wx.showToast({ title: added ? '已收藏' : '已取消', icon: 'success' });
  },

  /**
   * 打开原文。
   * 微信小程序不允许用代码直接跳外部 URL（web-view 需在后台配业务域名白名单），
   * 标准做法是复制链接 + 明确提示，用户粘到浏览器即可到达原文。
   */
  openUrl(url) {
    if (!url) {
      wx.showToast({ title: '该来源暂无直链', icon: 'none' });
      return;
    }
    wx.setClipboardData({
      data: url,
      success: function () {
        wx.showModal({
          title: '原文链接已复制',
          content: url,
          confirmText: '知道了',
          showCancel: false
        });
      }
    });
  },

  openPrimary() {
    this.openUrl(this.data.primaryUrl);
  },

  openSource(e) {
    this.openUrl(e.currentTarget.dataset.url);
  }
});
