[[English](README.md) | [简体中文](README.zh-CN.md)]

# Piccut

Piccut 是一个面向游戏素材处理场景的桌面图片切割工具。

当前版本：`v0.7`

适合用于：

- 从一张拼图中拆出多个独立素材
- 导出序列帧动画素材
- 去除常见纯色背景并导出透明 PNG
- 在导出前预览并手动微调切割区域

## 功能特性

- 自动切割拼图素材
- 手动新增、移动、缩放、删除切割框
- 切割结果预览
- 像素级放大镜检查
- 自定义命名前缀，例如 `ab1`、`ab2`、`ab3`
- 支持导出 `PNG`、`JPG`、`BMP`、`WEBP`
- 支持常见纯色背景去除
- 支持整文件夹批量处理
- Windows 下支持拖拽图片加载
- 支持深色 / 浅色主题
- 支持 Windows DPI 缩放

## 下载与使用

仓库中包含可直接运行的打包版本：

- `dist/Piccut.exe`

说明：

- 使用 EXE 版本不需要安装 Python。
- 当前版本面向 Windows 桌面环境。
- 默认导出目录为程序同级的 `output` 文件夹。

## 从源码运行

推荐环境：

- Windows 10 / 11
- Python 3.12 或相近版本

安装依赖：

```powershell
python -m pip install pillow opencv-python numpy tkinterdnd2 pyinstaller
```

运行：

```powershell
python app.py
```

## 基本使用流程

1. 打开图片或直接拖入窗口
2. 根据需要选择去背景模式
3. 点击自动切割生成切割框
4. 在右侧预览区检查结果
5. 必要时手动微调切割框
6. 设置导出前缀、格式和导出目录
7. 导出全部切图

## 项目结构

```text
Piccut_clean/
├─ app.py
├─ README.md
├─ README.zh-CN.md
├─ requirements.txt
├─ start_piccut.bat
├─ dist/
│  └─ Piccut.exe
└─ piccut/
   ├─ core/
   ├─ i18n/
   └─ ui/
```

## 开源协议

本项目采用 MIT License。
