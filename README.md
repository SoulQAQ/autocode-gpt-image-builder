# AutoCode GPT Image2

专门接入 AutoCode 网站 OpenAI 图片接口的 Windows 绘图客户端。

## 功能

- 文生图：`POST /v1/images/generations`
- 图生图 / 图片编辑：`POST /v1/images/edits`
- Responses 流式模式：`POST /v1/responses` + `image_generation`
- 支持 gpt-image2 主要参数：尺寸、自定义尺寸、质量、背景、格式、压缩、审核强度、张数、store、previous_response_id
- 本地保存输出图片与历史记录
- 本地 YAML 配置，API Key 保存在 `config/setting.yaml`

## 启动

```bat
setup.bat
start.bat
```

## 打包

```bat
build.bat
```

输出在 `dist\AutoCode-GPT-Image2.exe`。
