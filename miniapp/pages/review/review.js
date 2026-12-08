const WF = require('../../data/workflow.js');
const flow = require('../../utils/workflow.js');

Page({
  data: {
    date: WF.date,
    ready: false,
    hasScript: false,
    commentary: WF.commentary,
    sourceText: '',
    finalTitle: WF.commentary.title,
    pickedTitle: ''
  },

  onLoad(query) {
    const finalTopicId = WF.commentary.topicId;
    const selectedId = query.id || flow.finalId() || finalTopicId;
    const sourceText = WF.commentary.sources.join(' · ');

    if (selectedId === finalTopicId) {
      this.setData({
        ready: true,
        hasScript: true,
        sourceText: sourceText
      });
    } else {
      const byId = {};
      WF.shortlist.forEach(function (t) { byId[t.topicId] = t; });
      const picked = byId[selectedId];
      this.setData({
        ready: true,
        hasScript: false,
        pickedTitle: picked ? picked.title : '未选题目'
      });
    }
  },

  readFinal() {
    flow.setFinalId(WF.commentary.topicId);
    wx.redirectTo({ url: '/pages/review/review?id=' + WF.commentary.topicId });
  },

  backContext() {
    wx.navigateBack({ delta: 1 });
  }
});
