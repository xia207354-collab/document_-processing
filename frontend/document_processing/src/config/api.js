// API 配置
export const API_BASE_URL = 'http://127.0.0.1:8201';

export const API_ENDPOINTS = {
  PARSE_FILE: '/api/v1/multi_source_data_handler/data_handler/parse/file',
  PARSE_URL: '/api/v1/multi_source_data_handler/data_handler/parse/url',
  PARSE_AUDIO: '/api/v1/multi_source_data_handler/data_handler/parse/audio',
  PARSE_VIDEO: '/api/v1/multi_source_data_handler/data_handler/parse/video',
  REQUEST_LOGS: '/api/v1/multi_source_data_handler/data_handler/logs',
  DOWNLOAD_RESULT: '/api/v1/multi_source_data_handler/data_handler/download',
  PREVIEW_FILE: '/api/v1/multi_source_data_handler/data_handler/preview/file',
  PREVIEW_ASSET: '/api/v1/multi_source_data_handler/data_handler/preview/asset',
  PREVIEW_REMOTE_ASSET: '/api/v1/multi_source_data_handler/data_handler/preview/remote-asset',
};

// 默认配置
export const DEFAULT_CONFIG = {
  model_version: 'vlm',
  language: 'ch',
  enable_table: true,
  enable_formula: true,
  is_ocr: false,
  page_ranges: null,
  enhance_images: true,
  enhance_tables: true,
  enhance_code: true,
};
