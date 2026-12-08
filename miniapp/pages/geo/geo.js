const channels = require('../../data/channels.js');
const fresh = require('../../utils/freshness.js');

Page({
  data: {
    geo: channels.geo,
    list: [],
    warList: []
  },

  onLoad() {
    const cat = channels.categories.find(c => c.name === '地缘政治与战争');
    const list = cat ? cat.top : [];
    // 冲突议题优先（warScore 高）
    const warList = list.filter(x => x.warScore > 0 || /战争|军事|导弹|空袭|停火|冲突|军队|演习|制裁|袭击/.test(x.title + x.summary));
    this.setData({ list, warList });
  },

  goDetail(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: `/pages/detail/detail?id=${id}` });
  }
});
