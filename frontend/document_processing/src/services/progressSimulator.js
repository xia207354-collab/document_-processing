/**
 * Progress simulator.
 * Strategy: 0-90% simulated on the client, 90-97% slows down until backend completion.
 */

export const STAGES = [
  { id: 1, name: '接收文件', progress: [0, 12] },
  { id: 2, name: '建立 Hash 指纹', progress: [12, 24] },
  { id: 3, name: '识别文档类型', progress: [24, 40] },
  { id: 4, name: '提取正文内容', progress: [40, 68] },
  { id: 5, name: '分析图表与代码', progress: [68, 88] },
  { id: 6, name: '生成 Markdown', progress: [88, 100] },
];

export const createProgressSimulator = (onProgress, onComplete) => {
  let currentProgress = 0;
  let intervalId = null;
  let isRunning = false;
  let backendDone = false;

  const getCurrentStage = (progress) => {
    for (let i = 0; i < STAGES.length; i += 1) {
      const [start, end] = STAGES[i].progress;
      if (progress >= start && progress < end) {
        return i + 1;
      }
    }
    return STAGES.length;
  };

  const complete = () => {
    if (!isRunning && currentProgress === 100) {
      return;
    }
    if (intervalId) {
      clearInterval(intervalId);
    }
    currentProgress = 100;
    onProgress(100, STAGES.length);
    isRunning = false;
    if (onComplete) {
      onComplete();
    }
  };

  const start = () => {
    if (isRunning) {
      return;
    }

    isRunning = true;
    currentProgress = 0;

    intervalId = setInterval(() => {
      if (currentProgress < 90) {
        currentProgress += Math.random() * 1.2 + 0.8;
        if (currentProgress > 90) {
          currentProgress = 90;
        }
      } else if (currentProgress < 97) {
        currentProgress += Math.random() * 0.15 + 0.05;
        if (currentProgress > 97) {
          currentProgress = 97;
        }
      }

      if (backendDone) {
        complete();
        return;
      }

      const stage = getCurrentStage(currentProgress);
      onProgress(Math.floor(currentProgress), stage);
    }, 100);
  };

  const stop = () => {
    if (intervalId) {
      clearInterval(intervalId);
    }
    isRunning = false;
  };

  return {
    start,
    complete,
    markBackendDone: () => {
      backendDone = true;
      if (isRunning) {
        complete();
      }
    },
    stop,
    getProgress: () => currentProgress,
    isRunning: () => isRunning,
  };
};
