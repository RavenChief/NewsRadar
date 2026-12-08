const channels = require('../../data/channels.js');
const fresh = require('../../utils/freshness.js');

Page({
  data: {
    tech: channels.tech,
    list: [],
    paperCount: 0
  },

  onLoad() {
    // 各报纸头条（全部来源）的报纸家数：优先用频道数据预生成的统计
    let paperCount = (channels.papers && channels.papers.sourceCount) || 0;
    if (!paperCount) {
      const seen = {};
      [channels.geo && channels.geo.heads,
       channels.tech && channels.tech.heads,
       channels.geo && channels.geo.asia && channels.geo.asia.heads
      ].forEach(list => {
        (list || []).forEach(h => { if (h.source) seen[h.source] = 1; });
      });
      paperCount = Object.keys(seen).length;
    }
    this.setData({ list: this.pickTech(), paperCount: paperCount });
  },

  /** 全部科技报道：频道数据里只带 head，这里从分类清单取全量 */
  pickTech() {
    const cat = channels.categories.find(c => c.name === '科技');
    return cat ? cat.top : [];
  },

  onKeyword(e) {
    const word = e.currentTarget.dataset.word;
    wx.showToast({
      title: `词条：${word}`,
      icon: 'none',
      duration: 1600
    });
  },

  goPapers() {
    wx.navigateTo({ url: '/pages/papers/papers?channel=all' });
  },

  goDetail(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: `/pages/detail/detail?id=${id}` });
  }
});
