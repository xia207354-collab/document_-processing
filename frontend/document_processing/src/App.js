import React, { useEffect, useEffectEvent, useRef, useState } from 'react';
import { App as AntdApp, Button, Col, Layout, Row, Space, Typography, message } from 'antd';
import { FileTextOutlined, ReloadOutlined } from '@ant-design/icons';
import FileUpload from './components/FileUpload';
import FileManagement from './components/FileManagement';
import LogViewer from './components/LogViewer';
import ProgressDisplay from './components/ProgressDisplay';
import QueuePanel from './components/QueuePanel';
import { theme } from './config/theme';
import {
  createRequestId,
  fetchRequestLogs,
  parseAudio,
  parseFile,
  parseUrl,
  parseVideo,
} from './services/api';
import { createProgressSimulator } from './services/progressSimulator';
import { addProcessedFile, getProcessedFiles } from './services/storage';
import { generateErrorLog, generateSuccessLog } from './utils/logGenerator';

const { Header, Content } = Layout;
const { Title, Text } = Typography;

const AUDIO_EXTENSIONS = new Set(['mp3', 'wav', 'aac', 'flac', 'ogg', 'm4a']);
const VIDEO_EXTENSIONS = new Set(['mp4', 'mkv', 'avi', 'mov', 'webm', 'flv', 'wmv']);

const detectUploadSourceType = (file) => {
  const extension = file.name.split('.').pop()?.toLowerCase() || '';
  if (AUDIO_EXTENSIONS.has(extension)) {
    return 'audio';
  }
  if (VIDEO_EXTENSIONS.has(extension)) {
    return 'video';
  }
  return 'file';
};

function App() {
  const [progress, setProgress] = useState(0);
  const [currentStage, setCurrentStage] = useState(1);
  const [logs, setLogs] = useState([]);
  const [queue, setQueue] = useState([]);
  const [historyFiles, setHistoryFiles] = useState([]);
  const [isProcessing, setIsProcessing] = useState(false);
  const [currentSource, setCurrentSource] = useState(null);
  const simulatorRef = useRef(null);
  const logPollerRef = useRef(null);
  const latestLogIndexRef = useRef(0);
  const seenLogIndexesRef = useRef(new Set());

  useEffect(() => {
    setHistoryFiles(getProcessedFiles());
  }, []);

  useEffect(() => {
    return () => {
      if (logPollerRef.current) {
        window.clearInterval(logPollerRef.current);
      }
    };
  }, []);

  const appendLog = (entry) => {
    setLogs((current) => [...current, entry].slice(-120));
  };

  const applyProgressFromLogs = (items) => {
    items.forEach((item) => {
      const messageText = item.message || '';
      let nextStage = null;
      let nextProgress = null;

      if (
        messageText.includes('收到文件解析请求')
        || messageText.includes('收到 URL 解析请求')
        || messageText.includes('开始解析本地文件')
        || messageText.includes('开始解析远程文档')
      ) {
        nextStage = 1;
        nextProgress = 8;
      } else if (
        messageText.includes('创建输出目录')
        || messageText.includes('任务提交成功')
        || messageText.includes('提交 MinerU URL 解析任务')
        || messageText.includes('URL 自动识别完成')
      ) {
        nextStage = 2;
        nextProgress = 20;
      } else if (messageText.includes('state=waiting-file') || messageText.includes('state=pending')) {
        nextStage = 3;
        nextProgress = 34;
      } else if (messageText.includes('state=running')) {
        nextStage = 4;
        nextProgress = 56;
      } else if (messageText.includes('文件任务进度')) {
        const match = messageText.match(/extracted_pages=(\d+)\s+total_pages=(\d+)/);
        if (match) {
          const extractedPages = Number(match[1]);
          const totalPages = Number(match[2]);
          const ratio = totalPages > 0 ? extractedPages / totalPages : 0;
          nextStage = 4;
          nextProgress = Math.min(68, Math.max(42, Math.round(42 + ratio * 26)));
        }
      } else if (
        messageText.includes('开始下载 MinerU 结果')
        || messageText.includes('MinerU 结果下载完成')
        || messageText.includes('开始解压 MinerU 结果到输出目录')
        || messageText.includes('enhancement')
      ) {
        nextStage = 5;
        nextProgress = 84;
      } else if (messageText.includes('提取 Markdown 成功')) {
        nextStage = 6;
        nextProgress = 96;
      } else if (
        messageText.includes('解析完成')
        || messageText.includes('本地文件解析完成')
        || messageText.includes('远程文档解析完成')
      ) {
        nextStage = 6;
        nextProgress = 97;
      }

      if (nextStage) {
        setCurrentStage((current) => Math.max(current, nextStage));
      }

      if (nextProgress !== null) {
        setProgress((current) => Math.max(current, nextProgress));
      }
    });
  };

  const stopLogPolling = () => {
    if (logPollerRef.current) {
      window.clearInterval(logPollerRef.current);
      logPollerRef.current = null;
    }
  };

  const pollRequestLogs = async (requestId) => {
    try {
      const payload = await fetchRequestLogs(requestId, latestLogIndexRef.current);
      if (payload.logs?.length) {
        latestLogIndexRef.current = payload.latest_index || latestLogIndexRef.current;
        const freshLogs = payload.logs.filter((item) => {
          if (seenLogIndexesRef.current.has(item.index)) {
            return false;
          }
          seenLogIndexesRef.current.add(item.index);
          return true;
        });

        if (freshLogs.length) {
          applyProgressFromLogs(freshLogs);
          setLogs((current) => [...current, ...freshLogs].slice(-200));
        }
      }
    } catch (error) {
      void error;
    }
  };

  const startLogPolling = (requestId) => {
    latestLogIndexRef.current = 0;
    seenLogIndexesRef.current = new Set();
    stopLogPolling();
    void pollRequestLogs(requestId);
    logPollerRef.current = window.setInterval(() => {
      void pollRequestLogs(requestId);
    }, 1200);
  };

  const resetProgress = () => {
    simulatorRef.current?.stop();
    stopLogPolling();
    latestLogIndexRef.current = 0;
    seenLogIndexesRef.current = new Set();
    setProgress(0);
    setCurrentStage(1);
    setLogs([]);
    setCurrentSource(null);
    setIsProcessing(false);
  };

  const beginProcessing = (queueItem) => {
    setIsProcessing(true);
    setCurrentSource(queueItem);
    setProgress(0);
    setCurrentStage(1);
    setLogs([
      generateSuccessLog(`已接收${queueItem.sourceType === 'url' ? ' URL ' : '文件 '}任务：${queueItem.label}`),
    ]);
    startLogPolling(queueItem.requestId);

    simulatorRef.current = createProgressSimulator((nextProgress, stage) => {
      setProgress((current) => Math.max(current, nextProgress));
      setCurrentStage((current) => Math.max(current, stage));
      setQueue((current) =>
        current.map((item) =>
          item.id === queueItem.id
            ? { ...item, status: 'processing', progress: nextProgress }
            : item
        )
      );
    });

    simulatorRef.current.start();
  };

  const finalizeProcessing = (queueItem, result) => {
    simulatorRef.current?.markBackendDone();
    void pollRequestLogs(queueItem.requestId);
    stopLogPolling();
    appendLog(generateSuccessLog('后端处理已完成，正在整理展示结果'));

    const processedRecord = {
      fileName: result?.meta?.source_name || queueItem.fileName || queueItem.label,
      sourceName: result?.meta?.source_name || queueItem.label,
      sourceType: result?.meta?.source_type || queueItem.sourceType,
      sourceUrl: queueItem.sourceUrl || '',
      originalPath: queueItem.sourceUrl || queueItem.fileName || queueItem.label,
      outputPath: result?.meta?.output_path || '',
      markdown: result?.markdown || '',
      success: result?.success !== false,
      taskId: result?.task_id || '',
    };

    const nextFiles = addProcessedFile(processedRecord);
    setHistoryFiles(nextFiles);
    setQueue((current) =>
      current.map((item) =>
        item.id === queueItem.id ? { ...item, status: 'completed', progress: 100 } : item
      )
    );
    setIsProcessing(false);
    message.success('文档处理完成');
  };

  const markFailed = (queueItem, error) => {
    simulatorRef.current?.stop();
    void pollRequestLogs(queueItem.requestId);
    stopLogPolling();
    setIsProcessing(false);
    setQueue((current) =>
      current.map((item) =>
        item.id === queueItem.id ? { ...item, status: 'failed' } : item
      )
    );
    appendLog(generateErrorLog(error?.message || '处理失败'));
    message.error(error?.message || '处理失败');
  };

  const processFile = async (file) => {
    const sourceType = detectUploadSourceType(file);
    const queueItem = {
      id: `${Date.now()}`,
      label: file.name,
      fileName: file.name,
      sourceType,
      fileSize: file.size,
      status: 'waiting',
      progress: 0,
      file,
    };

    setQueue((current) => [...current, queueItem]);
  };

  const processQueueItem = useEffectEvent(async (queueItem) => {
    const requestId = createRequestId();
    const queueItemWithRequest = { ...queueItem, requestId };
    setQueue((current) =>
      current.map((item) =>
        item.id === queueItem.id ? { ...item, requestId, status: 'waiting' } : item
      )
    );
    beginProcessing(queueItemWithRequest);

    try {
      let result;
      if (queueItem.sourceType === 'url') {
        result = await parseUrl(queueItem.sourceUrl, { requestId });
      } else if (queueItem.sourceType === 'audio') {
        result = await parseAudio(queueItem.file, { requestId });
      } else if (queueItem.sourceType === 'video') {
        result = await parseVideo(queueItem.file, { requestId });
      } else {
        result = await parseFile(queueItem.file, { requestId });
      }
      finalizeProcessing(queueItemWithRequest, result);
    } catch (error) {
      markFailed(queueItemWithRequest, error);
    }
  });

  const processUrl = async (url) => {
    const queueItem = {
      id: `${Date.now()}`,
      label: url,
      sourceType: 'url',
      sourceUrl: url,
      status: 'waiting',
      progress: 0,
    };

    setQueue((current) => [...current, queueItem]);
  };

  // react-scripts 当前的 eslint 规则还不识别 useEffectEvent，这里保留最小豁免。
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (isProcessing) {
      return;
    }

    const nextItem = queue.find((item) => item.status === 'waiting');
    if (!nextItem) {
      return;
    }

    processQueueItem(nextItem);
  }, [queue, isProcessing]);

  const removeQueueItem = (id) => {
    setQueue((current) => current.filter((item) => item.id !== id));
  };

  return (
    <AntdApp>
      <Layout style={{ minHeight: '100vh', background: theme.background }}>
        <Header
          style={{
            background: 'rgba(255, 251, 235, 0.92)',
            borderBottom: `1px solid ${theme.border}`,
            padding: '16px 24px',
            height: 'auto',
            lineHeight: 'normal',
            display: 'flex',
            alignItems: 'flex-start',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: 16,
          }}
        >
          <Space size={12} align="start" style={{ flex: '1 1 320px', minWidth: 0 }}>
            <div
              style={{
                width: 42,
                height: 42,
                borderRadius: 14,
                background: 'linear-gradient(135deg, #D97706, #F59E0B)',
                display: 'grid',
                placeItems: 'center',
                color: '#fff',
                flex: '0 0 auto',
              }}
            >
              <FileTextOutlined />
            </div>
            <div style={{ minWidth: 0 }}>
              <Title level={4} style={{ margin: 0, lineHeight: 1.2 }}>
                文档处理台
              </Title>
              <Text
                type="secondary"
                style={{ display: 'block', marginTop: 4, lineHeight: 1.5, wordBreak: 'break-word' }}
              >
                上传、解析并管理 Markdown 结果
              </Text>
            </div>
          </Space>
          <Button icon={<ReloadOutlined />} onClick={resetProgress} style={{ flex: '0 0 auto' }}>
            重置当前视图
          </Button>
        </Header>
        <Content style={{ padding: '24px clamp(16px, 3vw, 24px)' }}>
          <Space direction="vertical" size={24} style={{ width: '100%' }}>
            <div
              style={{
                background: '#FFFDF7',
                border: `1px solid ${theme.border}`,
                borderRadius: theme.borderRadius.lg,
                padding: 24,
                boxShadow: theme.cardShadow,
              }}
            >
              <Title level={5}>处理工作台</Title>
              <Text type="secondary">
                当前来源：{currentSource ? currentSource.label : '尚未选择文件或 URL'}
              </Text>

              <div style={{ marginTop: 20 }}>
                <FileUpload
                  onFileSelect={processFile}
                  onUrlSubmit={processUrl}
                  disabled={isProcessing}
                />
              </div>

              <ProgressDisplay currentStage={currentStage} progress={progress} />

              <Row gutter={16}>
                <Col xs={24} lg={14}>
                  <LogViewer logs={logs} />
                </Col>
                <Col xs={24} lg={10}>
                  <QueuePanel queue={queue} onRemove={removeQueueItem} />
                </Col>
              </Row>
            </div>

            <FileManagement files={historyFiles} onFilesChange={setHistoryFiles} />
          </Space>
        </Content>
      </Layout>
    </AntdApp>
  );
}

export default App;
