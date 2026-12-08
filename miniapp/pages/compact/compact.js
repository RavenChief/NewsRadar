const NEWS = require('../../data/news.js');
const fresh = require('../../utils/freshness.js');

const STEP = 40;

function two(n) {
  return n < 10 ? '0' + n : '' + n;
}

Page({
  data: {
    rows: [],
    total: 0,
    shown: 0,
    allOpen: false,
    finished: false
  },

  onLoad() {
    this.open = {};
    this.base = fresh.withFreshness(NEWS.items).map(function (n, i) {
      return {
        id: n.id,
        no: two(i + 1),
        title: n.title,
        summary: n.summary || '（无摘要）',
        source: (n.sources || [])[0] || '',
        region: n.region || '',
        freshLabel: n.freshLabel,
        url: n.url || ''
      };
    });
    this.setData({ total: this.base.length });
    this.grow();
  },

  /** 分批渲染：首屏 40 条，之后每次追加 40 条 */
  grow() {
    const upto = Math.min(this.data.shown + STEP, this.base.length);
    const rows = this.base.slice(0, upto).map(function (r) {
      return Object.assign({}, r, { open: !!this.open[r.id] });
    }, this);
    this.setData({
      rows: rows,
      shown: upto,
      finished: upto >= this.base.length
    });
  },

  loadMore() {
    if (this.data.finished) return;
    this.grow();
  },

  toggle(e) {
    const id = e.currentTarget.dataset.id;
    const rows = this.data.rows;
    let idx = -1;
    for (let i = 0; i < rows.length; i++) {
      if (rows[i].id === id) { idx = i; break; }
    }
    if (idx < 0) return;
    const next = !rows[idx].open;
    this.open[id] = next;
    const patch = {};
    patch['rows[' + idx + '].open'] = next;
    this.setData(patch);
  },

  /** 一键全展开 / 全收起 */
  toggleAll() {
    const flag = !this.data.allOpen;
    this.open = {};
    if (flag) {
      this.data.rows.forEach(function (r) { this.open[r.id] = true; }, this);
    }
    this.setData({
      allOpen: flag,
      rows: this.data.rows.map(function (r) {
        return Object.assign({}, r, { open: flag });
      })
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
