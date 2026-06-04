import axios from 'axios';
import { API_BASE_URL, API_ENDPOINTS, DEFAULT_CONFIG } from '../config/api';

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 300000,
});

const extractApiError = (error) => {
  const payload = error?.response?.data;

  if (payload?.error?.message) {
    return new Error(payload.error.message);
  }

  if (typeof payload?.detail === 'string') {
    return new Error(payload.detail);
  }

  if (Array.isArray(payload?.detail) && payload.detail.length) {
    return new Error(payload.detail.map((item) => item?.msg || JSON.stringify(item)).join('; '));
  }

  return error instanceof Error ? error : new Error('Request failed');
};

const postMultipart = async (endpoint, file, config = {}, defaults = {}) => {
  try {
    const { requestId, ...restConfig } = config;
    const formData = new FormData();
    formData.append('file', file);

    const finalConfig = {
      ...defaults,
      ...restConfig,
    };

    Object.keys(finalConfig).forEach((key) => {
      if (finalConfig[key] !== null && finalConfig[key] !== undefined) {
        formData.append(key, finalConfig[key]);
      }
    });

    const response = await apiClient.post(endpoint, formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
        ...(requestId ? { 'X-Request-ID': requestId } : {}),
      },
    });

    return response.data;
  } catch (error) {
    throw extractApiError(error);
  }
};

export const parseFile = async (file, config = {}) => {
  return postMultipart(API_ENDPOINTS.PARSE_FILE, file, config, DEFAULT_CONFIG);
};

export const parseAudio = async (file, config = {}) => {
  return postMultipart(API_ENDPOINTS.PARSE_AUDIO, file, config, {
    model_version: 'tiny',
  });
};

export const parseVideo = async (file, config = {}) => {
  return postMultipart(API_ENDPOINTS.PARSE_VIDEO, file, config, {
    model_version: 'faster-whisper-tiny',
  });
};

export const parseUrl = async (url, config = {}) => {
  try {
    const { requestId, ...restConfig } = config;
    const finalConfig = { ...DEFAULT_CONFIG, ...restConfig };
    const response = await apiClient.post(
      API_ENDPOINTS.PARSE_URL,
      {
        url,
        ...finalConfig,
      },
      {
        headers: requestId ? { 'X-Request-ID': requestId } : {},
      }
    );

    return response.data;
  } catch (error) {
    throw extractApiError(error);
  }
};

export const checkTaskCompletion = async (taskId) => {
  void taskId;
  return true;
};

export const createRequestId = () => {
  return `req-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
};

export const fetchRequestLogs = async (requestId, after = 0) => {
  try {
    const response = await apiClient.get(`${API_ENDPOINTS.REQUEST_LOGS}/${requestId}`, {
      params: { after },
    });
    return response.data;
  } catch (error) {
    throw extractApiError(error);
  }
};

export const downloadResultBundle = async (markdownPath) => {
  try {
    const response = await apiClient.get(API_ENDPOINTS.DOWNLOAD_RESULT, {
      params: { markdown_path: markdownPath },
      responseType: 'blob',
    });

    const contentDisposition = response.headers['content-disposition'] || '';
    const utf8Match = contentDisposition.match(/filename\*\s*=\s*UTF-8''([^;]+)/i);
    const plainMatch = contentDisposition.match(/filename="?([^"]+)"?/i);
    let fileName = 'result.zip';

    if (utf8Match?.[1]) {
      try {
        fileName = decodeURIComponent(utf8Match[1]);
      } catch (error) {
        console.warn('Failed to decode UTF-8 download filename:', error);
      }
    } else if (plainMatch?.[1]) {
      fileName = plainMatch[1];
    }

    return {
      blob: response.data,
      fileName,
    };
  } catch (error) {
    throw extractApiError(error);
  }
};

export const buildPreviewFileUrl = (filePath) => {
  const query = new URLSearchParams({ path: filePath });
  return `${API_BASE_URL}${API_ENDPOINTS.PREVIEW_FILE}?${query.toString()}`;
};

export const buildPreviewAssetUrl = (markdownPath, assetPath) => {
  const query = new URLSearchParams({
    markdown_path: markdownPath,
    asset_path: assetPath,
  });
  return `${API_BASE_URL}${API_ENDPOINTS.PREVIEW_ASSET}?${query.toString()}`;
};

export const buildPreviewRemoteAssetUrl = (url) => {
  const query = new URLSearchParams({ url });
  return `${API_BASE_URL}${API_ENDPOINTS.PREVIEW_REMOTE_ASSET}?${query.toString()}`;
};
