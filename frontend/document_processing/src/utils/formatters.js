/**
 * 格式化工具函数
 */

import dayjs from 'dayjs';

/**
 * 格式化文件大小
 * @param {number} bytes - 字节数
 * @returns {string} - 格式化后的文件大小
 */
export const formatFileSize = (bytes) => {
  if (!bytes || bytes === 0) return '0 B';
  
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  
  return `${(bytes / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
};

/**
 * 格式化日期时间
 * @param {string|Date} date - 日期
 * @param {string} format - 格式化模板
 * @returns {string} - 格式化后的日期时间
 */
export const formatDateTime = (date, format = 'YYYY-MM-DD HH:mm:ss') => {
  if (!date) return '-';
  return dayjs(date).format(format);
};

/**
 * 格式化相对时间
 * @param {string|Date} date - 日期
 * @returns {string} - 相对时间描述
 */
export const formatRelativeTime = (date) => {
  if (!date) return '-';
  
  const now = dayjs();
  const target = dayjs(date);
  const diffMinutes = now.diff(target, 'minute');
  const diffHours = now.diff(target, 'hour');
  const diffDays = now.diff(target, 'day');
  
  if (diffMinutes < 1) return '刚刚';
  if (diffMinutes < 60) return `${diffMinutes} 分钟前`;
  if (diffHours < 24) return `${diffHours} 小时前`;
  if (diffDays < 7) return `${diffDays} 天前`;
  
  return formatDateTime(date, 'YYYY-MM-DD');
};

/**
 * 格式化文件名（截断过长的文件名）
 * @param {string} fileName - 文件名
 * @param {number} maxLength - 最大长度
 * @returns {string} - 格式化后的文件名
 */
export const formatFileName = (fileName, maxLength = 30) => {
  if (!fileName) return '-';
  if (fileName.length <= maxLength) return fileName;
  
  const ext = fileName.split('.').pop();
  const nameWithoutExt = fileName.substring(0, fileName.lastIndexOf('.'));
  const truncatedName = nameWithoutExt.substring(0, maxLength - ext.length - 4);
  
  return `${truncatedName}...${ext}`;
};

/**
 * 获取文件扩展名
 * @param {string} fileName - 文件名
 * @returns {string} - 文件扩展名
 */
export const getFileExtension = (fileName) => {
  if (!fileName) return '';
  const parts = fileName.split('.');
  return parts.length > 1 ? parts.pop().toLowerCase() : '';
};

/**
 * 获取文件类型图标
 * @param {string} fileName - 文件名
 * @returns {string} - 图标名称
 */
export const getFileIcon = (fileName) => {
  const ext = getFileExtension(fileName);
  
  const iconMap = {
    pdf: 'file-pdf',
    doc: 'file-word',
    docx: 'file-word',
    ppt: 'file-ppt',
    pptx: 'file-ppt',
    xls: 'file-excel',
    xlsx: 'file-excel',
    xlsm: 'file-excel',
    csv: 'file-excel',
    jpg: 'file-image',
    jpeg: 'file-image',
    png: 'file-image',
    gif: 'file-image',
    mp4: 'file-video',
    avi: 'file-video',
    mp3: 'file-audio',
    wav: 'file-audio',
    md: 'file-markdown',
    txt: 'file-text',
  };
  
  return iconMap[ext] || 'file';
};
