const WF = require('../../data/workflow.js');
const flow = require('../../utils/workflow.js');

const MAX = 5;

/** 把流程阶段映射成中文标签 */
function stageLabel(stage) {
  const map = {
    proposed: '已出今日候选，待选 5 题',
    researched: '历史材料已备，待选 1 题',
    selected: '已选定题目，待写',
    image_pending: '待确认配图',
    auditing: '审校中',
    ready: '已就绪，待发布',
    needs_human: '需人工处理',
    rejected: '已淘汰',
    published: '已发布'
  };
  return map[stage] || (stage ? stage : '流程进行中');
}

Page({
  data: {
    date: WF.date,
    ov: WF.overview,
    candidates: [],
    picked: [],
    stage: WF.stage || '',
    stageLabel: stageLabel(WF.stage),
    runId: WF.runId || ''
  },

  onShow() {
    const saved = flow.shortlist();
    this.render(saved);
  },

  render(picked) {
    const list = WF.candidates.map(function (c) {
      return Object.assign({}, c, { on: picked.indexOf(c.topicId) !== -1, multi: c.sourceCount >= 2 });
    });
    this.setData({ candidates: list, picked: picked.slice() });
  },

  toggle(e) {
    const id = e.currentTarget.dataset.id;
    const picked = this.data.picked.slice();
    const idx = picked.indexOf(id);
    if (idx !== -1) {
      picked.splice(idx, 1);
    } else {
      if (picked.length >= MAX) {
        wx.showToast({ title: '最多选 5 条，先取消一条', icon: 'none', duration: 1200 });
        return;
      }
      picked.push(id);
    }
    flow.setShortlist(picked);
    // 选题变化后，旧的终选失效
    flow.setFinalId(null);
    this.render(picked);
  },

  reset() {
    flow.clearShortlist();
    this.render([]);
    wx.showToast({ title: '已清空', icon: 'none', duration: 700 });
  },

  next() {
    if (this.data.picked.length !== MAX) {
      wx.showToast({ title: '请恰好选满 5 条', icon: 'none', duration: 1200 });
      return;
    }
    wx.navigateTo({ url: '/pages/context/context' });
  }
});
