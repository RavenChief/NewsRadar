const view = require('../../utils/view.js');

function mark(list, sel) {
  return list.map(function (it) {
    return { name: it.name, count: it.count, on: sel.indexOf(it.name) !== -1 };
  });
}

Page({
  data: {
    regions: [],
    categories: [],
    sources: [],
    freshKeys: [],
    multi: false,
    matchCount: 0,
    hasAny: false,
    fromCategory: ''
  },

  onLoad(query) {
    this.f = view.get();
    const q = query || {};
    // 从「分类显示」页跳进来时直接锁定该分类
    if (q.category) {
      this.f.categories = [q.category];
      this.setData({ fromCategory: q.category });
    }
    if (q.region) {
      this.f.regions = [q.region];
      this.setData({ fromCategory: q.region });
    }
    this.opt = view.options();
    this.render();
  },

  render() {
    const f = this.f;
    this.setData({
      regions: mark(this.opt.regions, f.regions),
      categories: mark(this.opt.categories, f.categories),
      sources: mark(this.opt.sources, f.sources),
      freshKeys: this.opt.freshKeys.map(function (k) {
        return { key: k.key, label: k.label, on: f.fresh.indexOf(k.key) !== -1 };
      }),
      multi: f.multi,
      matchCount: view.count(f),
      hasAny: !view.isEmpty(f)
    });
  },

  toggle(e) {
    const ds = e.currentTarget.dataset;
    const arr = this.f[ds.k];
    if (!arr) return;
    const i = arr.indexOf(ds.v);
    if (i === -1) {
      arr.push(ds.v);
    } else {
      arr.splice(i, 1);
    }
    this.render();
  },

  toggleMulti() {
    this.f.multi = !this.f.multi;
    this.render();
  },

  reset() {
    this.f = view.empty();
    this.setData({ fromCategory: '' });
    this.render();
  },

  apply() {
    if (!this.data.matchCount) {
      wx.showToast({ title: '没有符合条件的条目', icon: 'none' });
      return;
    }
    view.set(this.f);
    // 从「分类显示」页进来的，直接去首页看结果；从首页进来的，退回首页
    if (this.data.fromCategory) {
      wx.switchTab({ url: '/pages/index/index' });
      return;
    }
    const stack = getCurrentPages();
    if (stack.length > 1) {
      wx.navigateBack();
    } else {
      wx.switchTab({ url: '/pages/index/index' });
    }
  }
});
