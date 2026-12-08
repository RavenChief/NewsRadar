const NEWS = require('../../data/news.js');
const store = require('../../utils/store.js');

Page({
  data: { items: [] },
  onShow() {
    const ids = store.all();
    const items = ids.map(function (id) {
      return NEWS.items.find(function (n) { return n.id === id; });
    }).filter(Boolean).map(function (n, i) {
      return Object.assign({}, n, { no: i < 9 ? '0' + (i + 1) : '' + (i + 1) });
    });
    this.setData({ items: items });
  },
  goDetail(e) {
    wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id });
  },
  goHome() {
    wx.switchTab({ url: '/pages/index/index' });
  }
});
