import React, { useState } from 'react';
import { Upload, Button, Input, Tabs, Space, message } from 'antd';
import { UploadOutlined, LinkOutlined } from '@ant-design/icons';
import { theme } from '../config/theme';

const { Dragger } = Upload;

const FileUpload = ({ onFileSelect, onUrlSubmit, disabled }) => {
  const [activeTab, setActiveTab] = useState('file');
  const [url, setUrl] = useState('');

  const uploadProps = {
    name: 'file',
    multiple: true,
    beforeUpload: (file) => {
      const acceptedTypes = [
        'application/pdf',
        'image/jpeg',
        'image/png',
        'application/msword',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/vnd.ms-excel',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'text/csv',
        'application/vnd.ms-powerpoint',
        'application/vnd.openxmlformats-officedocument.presentationml.presentation',
        'video/mp4',
        'audio/mpeg',
      ];

      const acceptedExtensions = [
        'pdf',
        'jpg',
        'jpeg',
        'png',
        'doc',
        'docx',
        'xls',
        'xlsx',
        'xlsm',
        'csv',
        'ppt',
        'pptx',
        'mp4',
        'mp3',
        'wav',
        'txt',
        'md',
        'markdown',
        'htm',
        'html',
      ];
      const extension = file.name.split('.').pop()?.toLowerCase();
      const isValidType = acceptedTypes.includes(file.type) || acceptedExtensions.includes(extension);

      if (!isValidType) {
        message.error('不支持的文件类型');
        return Upload.LIST_IGNORE;
      }

      onFileSelect(file);
      return false;
    },
    disabled,
  };

  const handleUrlSubmit = () => {
    if (!url.trim()) {
      message.warning('请输入 URL');
      return;
    }
    onUrlSubmit(url.trim());
    setUrl('');
  };

  const tabItems = [
    {
      key: 'file',
      label: (
        <span>
          <UploadOutlined /> 文件上传
        </span>
      ),
      children: (
        <Dragger {...uploadProps} style={{ padding: '20px' }}>
          <p className='ant-upload-drag-icon'>
            <UploadOutlined style={{ color: theme.colors.primary }} />
          </p>
          <p className='ant-upload-text'>点击或拖拽文件到此区域上传</p>
          <p className='ant-upload-hint'>
            支持一次选择多个 PDF、图片、Word、Excel、PPT、音视频文件
          </p>
        </Dragger>
      ),
    },
    {
      key: 'url',
      label: (
        <span>
          <LinkOutlined /> URL 输入
        </span>
      ),
      children: (
        <Space.Compact style={{ width: '100%', padding: '20px' }}>
          <Input
            placeholder='请输入文档 URL'
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onPressEnter={handleUrlSubmit}
            disabled={disabled}
          />
          <Button
            type='primary'
            onClick={handleUrlSubmit}
            disabled={disabled}
            style={{
              backgroundColor: theme.colors.primary,
              borderColor: theme.colors.primary,
            }}
          >
            提交
          </Button>
        </Space.Compact>
      ),
    },
  ];

  return (
    <div style={{ marginBottom: theme.spacing.lg }}>
      <Tabs
        activeKey={activeTab}
        onChange={setActiveTab}
        items={tabItems}
        style={{
          backgroundColor: 'white',
          borderRadius: theme.borderRadius.lg,
          padding: theme.spacing.md,
        }}
      />
    </div>
  );
};

export default FileUpload;
