import React from 'react';
import { Progress } from 'antd';
import { CheckCircleOutlined, LoadingOutlined } from '@ant-design/icons';
import { theme } from '../config/theme';
import { STAGES } from '../services/progressSimulator';

const ProgressDisplay = ({ currentStage, progress }) => {
  const getStepStatus = (stageId) => {
    if (progress >= 100) return 'finish';
    if (stageId < currentStage) return 'finish';
    if (stageId === currentStage) return 'process';
    return 'wait';
  };

  return (
    <div
      style={{
        backgroundColor: 'white',
        borderRadius: theme.borderRadius.lg,
        padding: theme.spacing.lg,
        marginBottom: theme.spacing.lg,
      }}
    >
      <div style={{ marginBottom: theme.spacing.md }}>
        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            marginBottom: theme.spacing.sm,
          }}
        >
          <span style={{ fontWeight: 500 }}>总进度</span>
          <span style={{ color: theme.colors.primary, fontWeight: 600 }}>
            {progress}%
          </span>
        </div>
        <div
          style={{
            width: '100%',
            marginBottom: theme.spacing.lg,
          }}
        >
          <Progress
            percent={progress}
            showInfo={false}
            strokeColor={theme.colors.primary}
            trailColor={theme.colors.gray[200]}
            strokeLinecap="round"
          />
        </div>
      </div>

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))',
          gap: theme.spacing.sm,
        }}
      >
        {STAGES.map((stage) => {
          const status = getStepStatus(stage.id);
          const isActive = status === 'process';
          const isDone = status === 'finish';

          return (
            <div
              key={stage.id}
              style={{
                borderRadius: theme.borderRadius.lg,
                padding: `${theme.spacing.md}px ${theme.spacing.sm}px`,
                textAlign: 'center',
                border: `1px solid ${
                  isDone
                    ? theme.colors.success
                    : isActive
                    ? theme.colors.warning
                    : theme.colors.gray[200]
                }`,
                backgroundColor: isDone
                  ? '#ECFDF5'
                  : isActive
                  ? '#FFFBEB'
                  : '#FFFFFF',
                boxShadow: isActive ? '0 0 0 2px rgba(251, 191, 36, 0.18)' : 'none',
                transition: 'all 0.2s ease',
              }}
            >
              <div style={{ marginBottom: theme.spacing.xs }}>
                {isDone ? (
                  <CheckCircleOutlined style={{ color: theme.colors.success, fontSize: 18 }} />
                ) : isActive ? (
                  <LoadingOutlined style={{ color: theme.colors.warning, fontSize: 18 }} />
                ) : (
                  <span style={{ color: theme.colors.gray[500], fontWeight: 600 }}>{stage.id}</span>
                )}
              </div>
              <div style={{ fontSize: 13, fontWeight: 600, color: theme.textPrimary }}>{stage.name}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

export default ProgressDisplay;
