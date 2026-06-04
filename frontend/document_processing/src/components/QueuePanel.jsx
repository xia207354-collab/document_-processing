import React from 'react';
import { Card, List, Tag, Empty, Button } from 'antd';
import { CloseOutlined } from '@ant-design/icons';
import { theme } from '../config/theme';
import { formatFileSize } from '../utils/formatters';

const QueuePanel = ({ queue, onRemove }) => {
  const getStatusTag = (status) => {
    const statusConfig = {
      waiting: { color: 'default', text: '等待中' },
      processing: { color: 'processing', text: '处理中' },
      completed: { color: 'success', text: '已完成' },
      failed: { color: 'error', text: '失败' },
    };
    const config = statusConfig[status] || statusConfig.waiting;
    return <Tag color={config.color}>{config.text}</Tag>;
  };

  return (
    <Card
      title={`待处理队列 (${queue.length})`}
      style={{
        height: '300px',
      }}
      styles={{ body: {
        flex: 1,
        overflow: 'auto',
        padding: theme.spacing.md,
        height: 236,
      } }}
    >
      {queue.length === 0 ? (
        <Empty description='队列为空' />
      ) : (
        <List
          dataSource={queue}
          renderItem={(item) => (
            <List.Item
              style={{
                padding: theme.spacing.sm,
                borderBottom: `1px solid ${theme.colors.gray[200]}`,
              }}
              actions={[
                <Button
                  type='text'
                  size='small'
                  icon={<CloseOutlined />}
                  onClick={() => onRemove(item.id)}
                  disabled={item.status === 'processing'}
                />,
              ]}
            >
              <List.Item.Meta
                title={
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                    }}
                  >
                    <span
                      style={{
                        fontSize: '13px',
                        maxWidth: '200px',
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {item.fileName || item.url}
                    </span>
                    {getStatusTag(item.status)}
                  </div>
                }
                description={
                  <div style={{ fontSize: '12px', color: theme.colors.gray[500] }}>
                    {item.fileSize && formatFileSize(item.fileSize)}
                    {item.progress !== undefined ? ` • ${item.progress}%` : ''}
                  </div>
                }
              />
            </List.Item>
          )}
        />
      )}
    </Card>
  );
};

export default QueuePanel;
