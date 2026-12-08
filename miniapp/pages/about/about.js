const WF = require('../../data/workflow.js');

Page({
  data: {
    date: WF.date,
    count: WF.overview.totalItems,
    sourceCount: WF.overview.totalSources,
    clusterCount: WF.overview.totalClusters
  }
});
