const NEWS = require('../../data/news.js');
const WF = require('../../data/workflow.js');
const CH = require('../../data/channels.js');
const HOT = require('../../data/hot.js');
const store = require('../../utils/store.js');
const flow = require('../../utils/workflow.js');
const fresh = require('../../utils/freshness.js');
const view = require('../../utils/view.js');

function two(n) {
  return n < 10 ? '0' + n : '' + n;
}

/** 期号：由数据日期推出，形如 NO.20261207 */
function issueNo(date) {
  const digits = String(date || '').replace(/\D/g, '');
  return digits.length >= 8 ? digits.slice(0, 8) : '001';
}

Page({
  data: {
    date: WF.date,
    issueNo: issueNo(WF.date),
    ov: WF.overview,
    sourceNames: '',
    shortlistCount: 0,
    finalId: null,
    stepText: '第一步：从 20 条候选里勾选 5 个选题',
    ctaText: '开始选题',
    all: [],
    lead: null,
    items: [],
    query: '',
    savedCount: 0,
    groups: [],
    hot: HOT,
    filterActive: false,
    filterLabel: '',
    imageCount: 0,
    chStats: { tech: 0, techSources: 0, geo: 0, geoSources: 0 },
    techKeywords: [],
    geoTags: ['战争', '军事', '制裁', '台海', '中东']
  },

  onLoad() {
    // 带封面的条目数量：图片页只收这些
    this.setData({
      imageCount: HOT.items.filter(function (it) { return !!it.image; }).length
    });
    const names = WF.overview.topSources.slice(0, 6).map(function (s) { return s.name; });
    this.setData({ sourceNames: names.join('、') + ' 等' });

    // 频道统计
    this.setData({
      chStats: {
        tech: CH.tech.total,
        techSources: CH.tech.sourceCount,
        geo: CH.geo.total,
        geoSources: CH.geo.sourceCount
      },
      techKeywords: CH.tech.keywords.slice(0, 3).map(function (k) { return k.word; })
    });

    // 分类分组：只展示有条目的类型，每类取前 4 条
    const groups = CH.categories
      .filter(function (c) { return c.count > 0; })
      .map(function (c) {
        return {
          name: c.name,
          count: c.count,
          sourceCount: c.sourceCount,
          top: c.top.slice(0, 4)
        };
      });
    this.setData({ groups: groups });
  },

  onShow() {
    const picked = flow.shortlist();
    const finalId = flow.finalId();
    let stepText = '第一步：从 20 条候选里勾选 5 个选题';
    let ctaText = '开始选题';
    if (finalId) {
      stepText = '流程已完成 · 深评已就绪';
      ctaText = '查看深评';
    } else if (picked.length >= 5) {
      stepText = '第二步：为这 5 个选题理清来龙去脉';
      ctaText = '理脉络';
    } else if (picked.length > 0) {
      stepText = '已选 ' + picked.length + ' / 5 · 继续勾选';
      ctaText = '继续选题';
    }
    this.setData({ shortlistCount: picked.length, finalId: finalId, stepText: stepText, ctaText: ctaText });
    // 从「筛选」页返回时条件可能变了，重新取一次
    this.f = view.get();
    this.refresh(store.all());
  },

  refresh(savedIds) {
    const saved = savedIds || store.all();
    const decorated = fresh.withFreshness(NEWS.items).map(function (n, i) {
      return Object.assign({}, n, {
        saved: saved.indexOf(n.id) !== -1,
        no: two(i + 1)
      });
    });
    const f = this.f || view.get();
    const filtered = view.isEmpty(f) ? decorated : view.apply(decorated, f);
    const q = this.data.query;
    let list = filtered;
    if (q) {
      list = filtered.filter(function (n) {
        return (n.title + n.summary + n.sources.join('')).toLowerCase().indexOf(q) !== -1;
      });
    }
    list.forEach(function (n, i) { n.no = two(i + 1); });
    const active = !!q || !view.isEmpty(f);
    this.setData({
      all: decorated,
      lead: active ? null : list[0] || null,
      items: active ? list : list.slice(1),
      savedCount: saved.length,
      filterActive: !view.isEmpty(f),
      filterLabel: view.label(f)
    });
  },
  onSearch(e) {
    const q = (e.detail.value || '').trim().toLowerCase();
    this.setData({ query: q }, function () { this.refresh(); }.bind(this));
  },

  clearSearch() {
    this.setData({ query: '' }, function () { this.refresh(); }.bind(this));
  },

  goTopics() {
    const picked = flow.shortlist();
    const finalId = flow.finalId();
    if (finalId) {
      wx.navigateTo({ url: '/pages/review/review?id=' + finalId });
    } else if (picked.length >= 5) {
      wx.navigateTo({ url: '/pages/context/context' });
    } else {
      wx.switchTab({ url: '/pages/topics/topics' });
    }
  },

  goTech() {
    wx.navigateTo({ url: '/pages/tech/tech' });
  },

  goGeo() {
    wx.navigateTo({ url: '/pages/geo/geo' });
  },

  goMultiSource(e) {
    const idx = e.currentTarget.dataset.index;
    const item = this.data.ov.multiReports[idx];
    if (!item) return;
    const urls = item.sources.join(' · ');
    wx.showModal({
      title: item.title,
      content: '报道信源：' + urls,
      confirmText: '知道了',
      showCancel: false
    });
  },

  goSaved() {
    wx.switchTab({ url: '/pages/saved/saved' });
  },

  goCategory() {
    wx.navigateTo({ url: '/pages/category/category' });
  },

  /* ---- 功能键：每个键打开独立页面 ---- */

  goFilter() {
    wx.navigateTo({ url: '/pages/filter/filter' });
  },

  goCompact() {
    wx.navigateTo({ url: '/pages/compact/compact' });
  },

  goGallery() {
    // 本期新闻没有 og:image 时不要让用户进到空页面
    if (!this.data.imageCount) {
      wx.showToast({ title: '本期新闻暂无封面图', icon: 'none', duration: 1500 });
      return;
    }
    wx.navigateTo({ url: '/pages/gallery/gallery' });
  },

  goCategories() {
    wx.navigateTo({ url: '/pages/categories/categories' });
  },

  clearFilter() {
    view.clear();
    this.f = view.get();
    this.refresh();
  },

  goAbout() {
    wx.navigateTo({ url: '/pages/about/about' });
  },

  goDetail(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: '/pages/detail/detail?id=' + id });
  },

  /** 列表内直接取原文：复制源文章链接 */
  copyOrigin(e) {
    const url = e.currentTarget.dataset.url;
    if (!url) return;
    wx.setClipboardData({
      data: url,
      success: function () {
        wx.showToast({ title: '原文链接已复制', icon: 'none', duration: 1200 });
      }
    });
  },

  toggleSave(e) {
    const id = e.currentTarget.dataset.id;
    store.toggle(id);
    this.refresh();
    wx.showToast({ title: '已更新收藏', icon: 'none', duration: 800 });
  }
});
