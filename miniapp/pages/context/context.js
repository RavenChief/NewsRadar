const WF = require('../../data/workflow.js');
const flow = require('../../utils/workflow.js');

Page({
  data: {
    topics: [],
    finalId: null,
    coverage: WF.workflow.historyCoverage
  },

  onShow() {
    const picked = flow.shortlist();
    const finalId = flow.finalId();
    if (!picked.length) {
      wx.showToast({ title: '请先完成选题', icon: 'none' });
      return;
    }
    const byId = {};
    WF.shortlist.forEach(function (t) { byId[t.topicId] = t; });
    const topics = picked.map(function (id) {
      return byId[id] || null;
    }).filter(Boolean).map(function (t) {
      return Object.assign({}, t, { final: t.topicId === finalId });
    });
    this.setData({ topics: topics, finalId: finalId });
  },

  pick(e) {
    const id = e.currentTarget.dataset.id;
    flow.setFinalId(id);
    const topics = this.data.topics.map(function (t) {
      return Object.assign({}, t, { final: t.topicId === id });
    });
    this.setData({ topics: topics, finalId: id });
  },

  next() {
    if (!this.data.finalId) {
      wx.showToast({ title: '请先选 1 条', icon: 'none', duration: 1200 });
      return;
    }
    wx.navigateTo({ url: '/pages/review/review?id=' + this.data.finalId });
  }
});
