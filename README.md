# Document Processing

一个前后端分离的多源文档处理项目，支持将文档、图片、音视频和部分表格文件转换为 Markdown，并提供预览、下载、缓存和历史记录功能。

## 功能概览

- 本地文件上传并转换为 Markdown
- URL 文档解析
- 图片、PDF、Word、PPT 转 Markdown
- Audio / Video 转录为 Markdown
- Excel / CSV 本地转换为 Markdown
- 结果预览、资源下载、历史记录管理
- 基于文件内容 Hash 的缓存复用

## 当前支持的输入类型

### 文档类

- PDF
- DOC / DOCX
- PPT / PPTX
- XLS / XLSX / XLSM
- CSV

### 媒体类

- JPG / JPEG / PNG / GIF / BMP / WEBP / JP2
- MP3 / WAV / AAC / FLAC / OGG / M4A
- MP4 / MKV / AVI / MOV / WEBM / FLV / WMV

## 关键行为

### 1. Hash 缓存

上传文件会按文件内容计算 Hash。

- 输出目录命名：`原文件名_hash`
- Markdown 文件命名：`原文件名_hash.md`
- 缓存目录：`backend/app/multi_source_data_handler/cache`
- 结果目录：`backend/app/multi_source_data_handler/data`

同一个文件重复上传时，会优先尝试命中缓存。

### 2. 下载行为

下载接口现在只会打包：

- 当前 Markdown 文件
- 同级 `images/` 目录

不会再把原始文件、JSON 中间结果等一并下载。

### 3. Excel 转 Markdown

Excel 类文件走本地解析，不依赖 MinerU。

- 支持：`xls` / `xlsx` / `xlsm` / `csv`
- 当前不支持：Excel URL 解析
- 当前未保证：`xlsb` / `ods`

## 项目结构

```text
document_ processing/
├─ backend/
│  ├─ app/
│  │  └─ multi_source_data_handler/
│  │     ├─ api/
│  │     ├─ data/
│  │     ├─ cache/
│  │     ├─ schema/
│  │     └─ services/
│  ├─ core/
│  └─ main.py
├─ frontend/
│  └─ document_processing/
└─ README.md
```

## 启动方式

### 后端

在项目根目录执行：

```powershell
conda activate 环境
python backend/main.py
```

默认监听：

```text
http://127.0.0.1:8201
```

### 前端

在 `frontend/document_processing` 目录执行：

```powershell
npm start
```

默认前端会访问：

```text
http://127.0.0.1:8201
```

## 主要接口

- `POST /api/v1/multi_source_data_handler/data_handler/parse/file`
- `POST /api/v1/multi_source_data_handler/data_handler/parse/url`
- `POST /api/v1/multi_source_data_handler/data_handler/parse/audio`
- `POST /api/v1/multi_source_data_handler/data_handler/parse/video`
- `GET /api/v1/multi_source_data_handler/data_handler/download`
- `GET /api/v1/multi_source_data_handler/data_handler/preview/file`
- `GET /api/v1/multi_source_data_handler/data_handler/preview/asset`
- `GET /api/v1/multi_source_data_handler/data_handler/logs/{request_id}`

## 依赖说明

### 文档解析

项目当前代码依赖或可能用到：

- `fastapi`
- `uvicorn`
- `requests`
- `python-dotenv`
- `pymupdf` (`fitz`)
- `pandas`
- `openpyxl`
- `xlrd`

### 说明

- Excel 转 Markdown 当前实现不再依赖 `tabulate`
- 如果使用 MinerU 远程解析链路，需要保证对应配置可用

## 已知限制

- `xlsb` 和 `ods` 暂未接通
- Excel 的 URL 解析未实现，仅支持上传解析
- 超大表格目前会完整写入 Markdown，未做截断

## 建议

- 变更下载、缓存、命名逻辑后，优先重新上传文件验证新记录
- 若历史记录中的旧路径失效，可重新解析以刷新输出路径
