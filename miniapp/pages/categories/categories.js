const NEWS = require('../../data/news.js');
const view = require('../../utils/view.js');

const PREVIEW = 8;

Page({
  data: {
    cats: [],
    kinds: 0,
    total: 0,
    openCount: 0
  },

  onLoad() {
    const map = {};
    (NEWS.items || []).forEach(function (n) {
      const name = n.category || '未分类';
      if (!map[name]) map[name] = [];
      map[name].push(n);
    });

    const cats = Object.keys(map).map(function (name) {
      const items = map[name];
      const srcs = {};
      items.forEach(function (n) {
        (n.sources || []).forEach(function (s) { srcs[s] = true; });
      });
      return {
        name: name,
        count: items.length,
        sourceCount: Object.keys(srcs).length,
        preview: items.slice(0, PREVIEW).map(function (n, i) {
          return {
            id: n.id,
            no: i < 9 ? '0' + (i + 1) : '' + (i + 1),
            title: n.title,
            source: (n.sources || [])[0] || '',
            region: n.region || ''
          };
        }),
        open: false
      };
    }).sort(function (a, b) { return b.count - a.count; });

    this.setData({ cats: cats, kinds: cats.length, total: NEWS.items.length });
  },

  toggle(e) {
    const name = e.currentTarget.dataset.name;
    const cats = this.data.cats;
    let idx = -1;
    for (let i = 0; i < cats.length; i++) {
      if (cats[i].name === name) { idx = i; break; }
    }
    if (idx < 0) return;
    const patch = {};
    patch['cats[' + idx + '].open'] = !cats[idx].open;
    this.setData(patch);
  },

  toggleAll() {
    const flag = !(this.data.cats.length && this.data.cats.every(function (c) { return c.open; }));
    this.setData({
      cats: this.data.cats.map(function (c) {
        return Object.assign({}, c, { open: flag });
      })
    });
  },

  /** 这一类全部条目：写进筛选状态，回今日首页按该类过滤 */
  seeAll(e) {
    const name = e.currentTarget.dataset.name;
    view.set({ categories: [name] });
    wx.switchTab({ url: '/pages/index/index' });
  },

  goFilter(e) {
    const name = e.currentTarget.dataset.name;
    wx.navigateTo({
      url: '/pages/filter/filter' + (name ? '?category=' + encodeURIComponent(name) : '')
    });
  },

  goDetail(e) {
    wx.navigateTo({ url: '/pages/detail/detail?id=' + e.currentTarget.dataset.id });
  }
});
