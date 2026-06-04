import React, { useMemo, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import {
  Button,
  Card,
  Empty,
  Image,
  Input,
  Modal,
  Pagination,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  DeleteOutlined,
  DownloadOutlined,
  EyeOutlined,
  SearchOutlined,
} from '@ant-design/icons';
import { theme } from '../config/theme';
import {
  buildPreviewAssetUrl,
  buildPreviewFileUrl,
  buildPreviewRemoteAssetUrl,
  downloadResultBundle,
} from '../services/api';
import {
  deleteProcessedFile,
  deleteProcessedFiles,
} from '../services/storage';
import { formatDateTime, formatFileName } from '../utils/formatters';

const { Link, Paragraph, Text, Title } = Typography;

const pageOptions = [5, 10, 20, 50];
const PREVIEW_BLOCK_RE = /(<!--[\s\S]*?-->)|(<table[\s\S]*?<\/table>)|(<img\b[^>]*>)/gi;

const isRemoteAsset = (value = '') => /^(https?:)?\/\//i.test(value) || /^(data|blob):/i.test(value);

const extractHtmlAttribute = (html, name) => {
  const match = html.match(new RegExp(`${name}\\s*=\\s*["']([^"']*)["']`, 'i'));
  return match?.[1] || '';
};

const decorateTableHtml = (html) => {
  return html
    .replace(
      /<table/gi,
      '<table style="width:100%;border-collapse:collapse;margin:16px 0;background:#ffffff;font-size:14px;"'
    )
    .replace(
      /<(td|th)(\s|>)/gi,
      '<$1 style="border:1px solid #d9d9d9;padding:8px 12px;vertical-align:top;"$2'
    )
    .replace(/<tr>/gi, '<tr style="background:#ffffff;">');
};

const tokenizePreviewContent = (markdown = '') => {
  const segments = [];
  let lastIndex = 0;
  let match;

  while ((match = PREVIEW_BLOCK_RE.exec(markdown)) !== null) {
    const [rawBlock, commentBlock, tableBlock, imageBlock] = match;

    if (match.index > lastIndex) {
      const text = markdown.slice(lastIndex, match.index);
      if (text.trim()) {
        segments.push({ type: 'markdown', content: text });
      }
    }

    if (commentBlock) {
      lastIndex = match.index + rawBlock.length;
      continue;
    }

    if (tableBlock) {
      segments.push({ type: 'table', content: tableBlock });
    } else if (imageBlock) {
      segments.push({
        type: 'html-image',
        src: extractHtmlAttribute(imageBlock, 'src'),
        alt: extractHtmlAttribute(imageBlock, 'alt'),
      });
    }

    lastIndex = match.index + rawBlock.length;
  }

  if (lastIndex < markdown.length) {
    const text = markdown.slice(lastIndex);
    if (text.trim()) {
      segments.push({ type: 'markdown', content: text });
    }
  }

  return segments.length ? segments : [{ type: 'markdown', content: markdown }];
};

const FileManagement = ({ files, onFilesChange }) => {
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(5);
  const [selectedRowKeys, setSelectedRowKeys] = useState([]);
  const [previewRecord, setPreviewRecord] = useState(null);

  const filteredFiles = useMemo(() => {
    const value = keyword.trim().toLowerCase();
    if (!value) {
      return files;
    }

    return files.filter((file) => {
      return [file.fileName, file.sourceUrl, file.originalPath, file.outputPath]
        .filter(Boolean)
        .some((item) => item.toLowerCase().includes(value));
    });
  }, [files, keyword]);

  const paginatedFiles = useMemo(() => {
    const start = (page - 1) * pageSize;
    return filteredFiles.slice(start, start + pageSize);
  }, [filteredFiles, page, pageSize]);

  const previewMarkdown = previewRecord?.markdown || '# 暂无 Markdown 内容';
  const previewSegments = useMemo(
    () => tokenizePreviewContent(previewMarkdown),
    [previewMarkdown]
  );

  const triggerBrowserDownload = (blob, fileName) => {
    const href = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = href;
    anchor.download = fileName;
    anchor.click();
    URL.revokeObjectURL(href);
  };

  const handleDelete = (id) => {
    const nextFiles = deleteProcessedFile(id);
    onFilesChange(nextFiles);
    setSelectedRowKeys((current) => current.filter((item) => item !== id));
    if (previewRecord?.id === id) {
      setPreviewRecord(null);
    }
    message.success('已删除记录');
  };

  const handleBatchDelete = () => {
    if (!selectedRowKeys.length) {
      message.warning('请先选择文件');
      return;
    }

    const nextFiles = deleteProcessedFiles(selectedRowKeys);
    onFilesChange(nextFiles);
    setSelectedRowKeys([]);
    if (previewRecord && selectedRowKeys.includes(previewRecord.id)) {
      setPreviewRecord(null);
    }
    message.success('已删除选中文件');
  };

  const handleDownload = async (record) => {
    if (record.outputPath) {
      try {
        const { blob, fileName } = await downloadResultBundle(record.outputPath);
        triggerBrowserDownload(blob, fileName || 'result.zip');
        return;
      } catch (error) {
        message.error(error?.message || '资源包下载失败，请重新解析后再下载');
        return;
      }
    }

    message.warning('当前记录缺少可下载的输出路径，请重新解析后再下载');
  };

  const handleBatchDownload = () => {
    if (!selectedRowKeys.length) {
      message.warning('请先选择文件');
      return;
    }

    const selectedFiles = files.filter((file) => selectedRowKeys.includes(file.id));
    selectedFiles.forEach((record, index) => {
      window.setTimeout(() => {
        void handleDownload(record);
      }, index * 180);
    });
    message.success(`已开始批量下载 ${selectedFiles.length} 个文件`);
  };

  const openPreview = (record) => {
    setPreviewRecord(record);
  };

  const buildImageSource = (record, source = '') => {
    if (!source) {
      return '';
    }
    if (isRemoteAsset(source)) {
      return buildPreviewRemoteAssetUrl(source);
    }
    if (/^[a-zA-Z]:[\\/]/.test(source)) {
      return buildPreviewFileUrl(source);
    }
    if (!record?.outputPath) {
      return source;
    }
    return buildPreviewAssetUrl(record.outputPath, source);
  };

  const markdownComponents = {
    h1: ({ children }) => <Title level={2}>{children}</Title>,
    h2: ({ children }) => <Title level={3}>{children}</Title>,
    h3: ({ children }) => <Title level={4}>{children}</Title>,
    p: ({ children }) => <Paragraph style={{ lineHeight: 1.8 }}>{children}</Paragraph>,
    a: ({ href, children }) => (
      <a href={href} target="_blank" rel="noreferrer">
        {children}
      </a>
    ),
    img: ({ src, alt }) => {
      const imageSource = buildImageSource(previewRecord, src);
      return (
        <div style={{ margin: '16px 0' }}>
          <Image
            src={imageSource}
            alt={alt || ''}
            style={{ maxWidth: '100%', borderRadius: 12 }}
          />
          {alt ? (
            <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
              {alt}
            </Text>
          ) : null}
        </div>
      );
    },
    code: ({ inline, children }) => {
      if (inline) {
        return (
          <code style={{ background: '#f5f5f5', padding: '2px 6px', borderRadius: 6 }}>
            {children}
          </code>
        );
      }

      return (
        <pre
          style={{
            background: '#1f2937',
            color: '#f9fafb',
            padding: 16,
            borderRadius: 12,
            overflowX: 'auto',
          }}
        >
          <code>{children}</code>
        </pre>
      );
    },
  };

  const columns = [
    {
      title: '文件',
      dataIndex: 'fileName',
      key: 'fileName',
      width: 220,
      render: (_, record) => {
        return (
          <Space direction="vertical" size={2}>
            <Text strong>{formatFileName(record.fileName || record.sourceName || '未命名文件', 26)}</Text>
            <Text type="secondary">{record.sourceType === 'url' ? '来源：URL' : '来源：本地文件'}</Text>
          </Space>
        );
      },
    },
    {
      title: '原始来源',
      dataIndex: 'originalPath',
      key: 'originalPath',
      render: (_, record) => {
        return (
          <Space direction="vertical" size={2}>
            <Text copyable={{ text: record.sourceUrl || record.originalPath || '' }}>
              {record.sourceUrl || record.originalPath || '-'}
            </Text>
            <Text type="secondary">{formatDateTime(record.timestamp)}</Text>
          </Space>
        );
      },
    },
    {
      title: '输出路径',
      dataIndex: 'outputPath',
      key: 'outputPath',
      render: (value, record) => {
        return (
          <Space direction="vertical" size={2}>
            <Text copyable={{ text: value || '' }}>{value || '-'}</Text>
            <Tag color={record.success === false ? 'error' : 'success'}>
              {record.success === false ? '失败' : '已生成'}
            </Tag>
          </Space>
        );
      },
    },
    {
      title: '操作',
      key: 'actions',
      width: 250,
      render: (_, record) => {
        return (
          <Space wrap>
            <Button size="small" icon={<EyeOutlined />} onClick={() => openPreview(record)}>
              预览
            </Button>
            <Button size="small" icon={<DownloadOutlined />} onClick={() => void handleDownload(record)}>
              下载
            </Button>
            <Button size="small" danger icon={<DeleteOutlined />} onClick={() => handleDelete(record.id)}>
              删除
            </Button>
          </Space>
        );
      },
    },
  ];

  return (
    <>
      <Card
        title="已处理文件管理"
        style={{ borderRadius: theme.borderRadius.lg, boxShadow: theme.cardShadow }}
        extra={<Text type="secondary">共 {filteredFiles.length} 条记录</Text>}
      >
        <Space
          style={{ display: 'flex', justifyContent: 'space-between', marginBottom: theme.spacing.md }}
          wrap
        >
          <Input
            allowClear
            prefix={<SearchOutlined />}
            placeholder="搜索文件名、来源地址或输出路径"
            style={{ width: 320 }}
            value={keyword}
            onChange={(event) => {
              setKeyword(event.target.value);
              setPage(1);
            }}
          />
          <Space>
            <Button icon={<DownloadOutlined />} onClick={handleBatchDownload}>
              批量下载
            </Button>
            <Button danger icon={<DeleteOutlined />} onClick={handleBatchDelete}>
              删除选中
            </Button>
            <Space size="small">
              <Text type="secondary">每页</Text>
              <Select
                value={pageSize}
                options={pageOptions.map((value) => ({ value, label: `${value} 条` }))}
                onChange={(value) => {
                  setPageSize(value);
                  setPage(1);
                }}
                style={{ width: 100 }}
              />
            </Space>
          </Space>
        </Space>

        <Table
          rowKey="id"
          columns={columns}
          dataSource={paginatedFiles}
          pagination={false}
          rowSelection={{
            selectedRowKeys,
            onChange: setSelectedRowKeys,
          }}
          locale={{ emptyText: '暂无已处理文件' }}
          scroll={{ x: 1100 }}
        />

        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: theme.spacing.md }}>
          <Link
            onClick={() => {
              if (!filteredFiles.length) {
                message.info('暂无文件可操作');
              }
            }}
          >
            支持预览、搜索、分页、批量下载和删除
          </Link>
          <Pagination
            current={page}
            pageSize={pageSize}
            total={filteredFiles.length}
            showSizeChanger={false}
            onChange={setPage}
          />
        </div>
      </Card>

      <Modal
        open={Boolean(previewRecord)}
        onCancel={() => setPreviewRecord(null)}
        footer={null}
        width={960}
        title={previewRecord ? `Markdown 预览 · ${previewRecord.fileName || previewRecord.sourceName || '文档'}` : 'Markdown 预览'}
      >
        {previewRecord ? (
          <div style={{ maxHeight: '72vh', overflow: 'auto', paddingRight: 8 }}>
            <div
              style={{
                background: '#fffdf7',
                border: `1px solid ${theme.border}`,
                borderRadius: theme.borderRadius.lg,
                padding: 24,
              }}
            >
              {previewSegments.length ? previewSegments.map((segment, index) => {
                if (segment.type === 'table') {
                  return (
                    <div
                      key={`table-${index}`}
                      style={{ overflowX: 'auto', margin: '16px 0' }}
                      dangerouslySetInnerHTML={{ __html: decorateTableHtml(segment.content) }}
                    />
                  );
                }

                if (segment.type === 'html-image') {
                  const imageSource = buildImageSource(previewRecord, segment.src);
                  return (
                    <div key={`image-${index}`} style={{ margin: '16px 0' }}>
                      <Image
                        src={imageSource}
                        alt={segment.alt || ''}
                        style={{ maxWidth: '100%', borderRadius: 12 }}
                      />
                      {segment.alt ? (
                        <Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
                          {segment.alt}
                        </Text>
                      ) : null}
                    </div>
                  );
                }

                return (
                  <ReactMarkdown key={`markdown-${index}`} components={markdownComponents}>
                    {segment.content}
                  </ReactMarkdown>
                );
              }) : <Empty description="暂无可预览内容" />}
            </div>
          </div>
        ) : (
          <Empty description="暂无可预览内容" />
        )}
      </Modal>
    </>
  );
};

export default FileManagement;
