const NEWS = require('../../data/news.js');

function decorate(list) {
  return list.map(function (n, i) {
    return Object.assign({}, n, { no: i < 9 ? '0' + (i + 1) : '' + (i + 1) });
  });
}

Page({
  data: {
    regions: [],
    active: '全部',
    items: []
  },
  onLoad() {
    const counts = {};
    NEWS.items.forEach(function (n) { counts[n.region] = (counts[n.region] || 0) + 1; });
    const regions = [{ name: '全部', count: NEWS.items.length }].concat(
      Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; })
        .map(function (r) { return { name: r, count: counts[r] }; })
    );
    this.setData({ regions: regions, items: decorate(NEWS.items) });
  },
  pick(e) {
    const r = e.currentTarget.dataset.name;
    const list = r === '全部' ? NEWS.items : NEWS.items.filter(function (n) { return n.region === r; });
    this.setData({ active: r, items: decorate(list) });
  },
  goDetail(e) {
    wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id });
  }
});
