/**
 * localStorage 管理
 * 用于存储已处理的文件历史记录
 */

const STORAGE_KEY = 'document_processing_files';

/**
 * 获取所有已处理的文件
 * @returns {Array} - 文件列表
 */
export const getProcessedFiles = () => {
  try {
    const data = localStorage.getItem(STORAGE_KEY);
    return data ? JSON.parse(data) : [];
  } catch (error) {
    console.error('Failed to get processed files:', error);
    return [];
  }
};

/**
 * 添加已处理的文件
 * @param {Object} file - 文件信息
 * @returns {Array} - 更新后的文件列表
 */
export const addProcessedFile = (file) => {
  try {
    const files = getProcessedFiles();
    const newFile = {
      id: Date.now().toString(),
      timestamp: new Date().toISOString(),
      ...file,
    };
    files.unshift(newFile); // 最新的放在前面
    localStorage.setItem(STORAGE_KEY, JSON.stringify(files));
    return files;
  } catch (error) {
    console.error('Failed to add processed file:', error);
    return getProcessedFiles();
  }
};

/**
 * 删除已处理的文件
 * @param {string} id - 文件 ID
 * @returns {Array} - 更新后的文件列表
 */
export const deleteProcessedFile = (id) => {
  try {
    const files = getProcessedFiles();
    const updatedFiles = files.filter(f => f.id !== id);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(updatedFiles));
    return updatedFiles;
  } catch (error) {
    console.error('Failed to delete processed file:', error);
    return getProcessedFiles();
  }
};

/**
 * 批量删除已处理的文件
 * @param {Array<string>} ids - 文件 ID 列表
 * @returns {Array} - 更新后的文件列表
 */
export const deleteProcessedFiles = (ids) => {
  try {
    const files = getProcessedFiles();
    const updatedFiles = files.filter(f => !ids.includes(f.id));
    localStorage.setItem(STORAGE_KEY, JSON.stringify(updatedFiles));
    return updatedFiles;
  } catch (error) {
    console.error('Failed to delete processed files:', error);
    return getProcessedFiles();
  }
};

/**
 * 清空所有已处理的文件
 */
export const clearProcessedFiles = () => {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch (error) {
    console.error('Failed to clear processed files:', error);
  }
};

/**
 * 搜索已处理的文件
 * @param {string} keyword - 搜索关键词
 * @returns {Array} - 匹配的文件列表
 */
export const searchProcessedFiles = (keyword) => {
  try {
    const files = getProcessedFiles();
    if (!keyword) return files;
    
    const lowerKeyword = keyword.toLowerCase();
    return files.filter(file => 
      file.fileName?.toLowerCase().includes(lowerKeyword) ||
      file.sourceUrl?.toLowerCase().includes(lowerKeyword)
    );
  } catch (error) {
    console.error('Failed to search processed files:', error);
    return [];
  }
};
