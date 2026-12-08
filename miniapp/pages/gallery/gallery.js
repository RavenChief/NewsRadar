const HOT = require('../../data/hot.js');

Page({
  data: {
    chips: [],
    active: '全部',
    cards: [],
    total: 0
  },

  onLoad() {
    // 只有挂着源网页 og:image 的条目才有封面；无图条目不进图片页
    this.all = HOT.items.filter(function (it) { return !!it.image; }).map(function (it) {
      return {
        id: it.id,
        no: it.no,
        title: it.title,
        summary: it.summary || '',
        category: it.category || '未分类',
        region: it.region || '',
        source: (it.sources || [])[0] || '',
        sourceCount: (it.sources || []).length,
        url: it.url || '',
        image: it.image
      };
    });

    const counts = {};
    this.all.forEach(function (c) { counts[c.category] = (counts[c.category] || 0) + 1; });
    const chips = [{ name: '全部', count: this.all.length }].concat(
      Object.keys(counts)
        .sort(function (a, b) { return counts[b] - counts[a]; })
        .map(function (k) { return { name: k, count: counts[k] }; })
    );

    this.setData({ chips: chips, total: this.all.length });
    this.render('全部');
  },

  render(active) {
    const list = active === '全部'
      ? this.all
      : this.all.filter(function (c) { return c.category === active; });
    this.setData({ active: active, cards: list });
  },

  pick(e) {
    this.render(e.currentTarget.dataset.name);
  },

  /** 图片加载失败（源站撤回或文件缺失）时静默移除该卡片 */
  onImgError(e) {
    const id = e.currentTarget.dataset.id;
    this.all = this.all.filter(function (c) { return c.id !== id; });
    this.setData({
      cards: this.data.cards.filter(function (c) { return c.id !== id; }),
      total: this.all.length
    });
  },

  goDetail(e) {
    wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id });
  },

  copyOrigin(e) {
    const url = e.currentTarget.dataset.url;
    if (!url) {
      wx.showToast({ title: '这条没有原文链接', icon: 'none' });
      return;
    }
    wx.setClipboardData({
      data: url,
      success: function () {
        wx.showToast({ title: '原文链接已复制', icon: 'none', duration: 1200 });
      }
    });
  }
});
