import React, { useEffect, useRef } from 'react';
import { Card, Empty } from 'antd';
import { theme } from '../config/theme';

const LogViewer = ({ logs }) => {
  const logEndRef = useRef(null);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [logs]);

  return (
    <Card
      title='处理日志'
      style={{
        height: '300px',
      }}
      styles={{ body: {
        flex: 1,
        overflow: 'auto',
        backgroundColor: theme.colors.gray[50],
        fontFamily: 'monospace',
        fontSize: '12px',
        padding: theme.spacing.md,
        height: 236,
      } }}
    >
      {logs.length === 0 ? (
        <Empty description='暂无日志' />
      ) : (
        <div>
          {logs.map((log, index) => (
            <div
              key={index}
              style={{
                marginBottom: theme.spacing.xs,
                color: theme.colors.gray[700],
                lineHeight: 1.6,
              }}
            >
              <span style={{ color: theme.colors.gray[500] }}>
                [{log.timestamp}]
              </span>{' '}
              <span
                style={{
                  color:
                    log.level === 'error'
                      ? theme.colors.error
                      : log.level === 'warning'
                      ? theme.colors.warning
                      : log.level === 'success'
                      ? theme.colors.success
                      : theme.colors.gray[700],
                }}
              >
                {log.message}
              </span>
            </div>
          ))}
          <div ref={logEndRef} />
        </div>
      )}
    </Card>
  );
};

export default LogViewer;
