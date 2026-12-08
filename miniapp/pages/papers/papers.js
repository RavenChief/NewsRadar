const channels = require('../../data/channels.js');
const fresh = require('../../utils/freshness.js');

/**
 * 各报纸头条。
 *
 * channel 参数：
 *   all（默认）—— 全部来源，科技 + 地缘 + 亚洲视角合并，同一家报纸只留一条头条
 *   tech       —— 仅科技类信源
 *   geo        —— 仅地缘/亚洲视角信源
 *
 * 默认用 all 的原因：页面标题是「各报纸头条」，只展示单一频道会让
 * 「10 家来源」缩水成 2 家，用户会以为抓取失败。
 */
function mergeHeads() {
  // 优先用频道数据里预生成的「全部来源头条」——它按当期全部来源生成，
  // 不会漏掉财经等其他分类的来源
  if (channels.papers && channels.papers.heads && channels.papers.heads.length) {
    return channels.papers.heads;
  }
  const seen = {};
  const out = [];
  const push = function (list) {
    (list || []).forEach(function (h) {
      const key = h.source || h.id;
      if (!key || seen[key]) return;
      seen[key] = 1;
      out.push(h);
    });
  };
  push(channels.geo && channels.geo.heads);
  push(channels.tech && channels.tech.heads);
  push(channels.geo && channels.geo.asia && channels.geo.asia.heads);
  return out;
}

Page({
  data: {
    channel: 'all',
    channelLabel: 'FRONT PAGES · 各报头版',
    title: '各报纸头条',
    papers: [],
    groups: [],
    totalItems: 0
  },

  onLoad(query) {
    const ch = (query && query.channel === 'geo') ? 'geo'
      : ((query && query.channel === 'tech') ? 'tech' : 'all');
    let heads;
    let label;
    let title;
    if (ch === 'geo') {
      heads = channels.geo.heads;
      label = 'FRONT PAGES · 地缘版';
      title = '地缘报纸头条';
    } else if (ch === 'tech') {
      heads = channels.tech.heads;
      label = 'FRONT PAGES · 科技版';
      title = '科技报纸头条';
    } else {
      heads = mergeHeads();
      label = 'FRONT PAGES · 各报头版';
      title = '各报纸头条';
    }

    // 按地区分组，像报纸的「国际版 / 本地版」分区
    const byRegion = {};
    heads.forEach(h => {
      const r = h.region || '其他';
      (byRegion[r] = byRegion[r] || []).push(h);
    });
    const order = ['中国大陆', '台湾地区', '其他华语', '日本', '欧美'];
    const groups = Object.keys(byRegion)
      .sort((a, b) => {
        const ia = order.indexOf(a);
        const ib = order.indexOf(b);
        return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
      })
      .map(name => ({ name, papers: byRegion[name] }));

    this.setData({
      channel: ch,
      channelLabel: label,
      title: title,
      papers: heads,
      groups,
      totalItems: heads.length
    });
  },

  goDetail(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: `/pages/detail/detail?id=${id}` });
  }
});
