import dayjs from 'dayjs';

const LOG_TEMPLATES = {
  1: [
    '开始接收文件...',
    '正在登记上传任务...',
    '正在记录文件基础信息...',
    '文件接收完成',
  ],
  2: [
    '开始建立 Hash 指纹...',
    '正在生成文件唯一标识...',
    '正在准备缓存与去重信息...',
    'Hash 指纹建立完成',
  ],
  3: [
    '开始识别文档类型...',
    '正在判断文档解析链路...',
    '正在匹配版面识别策略...',
    '文档类型识别完成',
  ],
  4: [
    '开始提取正文内容...',
    '正在抽取文本与页面信息...',
    '正在识别段落、标题与正文...',
    '正文内容提取完成',
  ],
  5: [
    '开始分析图表与代码...',
    '正在处理图像、表格与代码块...',
    '正在补充图表与代码语义...',
    '图表与代码分析完成',
  ],
  6: [
    '开始生成 Markdown...',
    '正在整理 Markdown 结构...',
    '正在写入最终输出内容...',
    'Markdown 生成完成',
  ],
};

export const generateLog = (stage, index) => {
  const templates = LOG_TEMPLATES[stage] || [];
  const message = templates[index % templates.length] || '处理中...';

  return {
    id: Date.now() + Math.random(),
    timestamp: dayjs().format('HH:mm:ss'),
    message,
    level: 'info',
  };
};

export const generateErrorLog = (message) => {
  return {
    id: Date.now() + Math.random(),
    timestamp: dayjs().format('HH:mm:ss'),
    message,
    level: 'error',
  };
};

export const generateSuccessLog = (message) => {
  return {
    id: Date.now() + Math.random(),
    timestamp: dayjs().format('HH:mm:ss'),
    message,
    level: 'success',
  };
};
