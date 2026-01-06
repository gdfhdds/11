# WebPath医疗数据集爬虫系统

这是一个用于爬取WebPath医疗数据集网站（https://webpath.med.utah.edu/）的完整爬虫系统。

## 功能特点

- ✅ 递归爬取网站所有页面
- ✅ 自动下载页面中的图片
- ✅ 将网页内容转换为PDF格式
- ✅ 按分类自动组织文件结构
- ✅ 智能去重，避免重复爬取
- ✅ 完整的错误处理和日志记录
- ✅ **完整的断点续传功能**（自动保存和恢复进度）

## 安装依赖

```bash
pip install -r requirements.txt
```

**安装Playwright浏览器**（用于PDF生成）：
```bash
playwright install chromium
```

**注意**: 本爬虫使用Playwright替代WeasyPrint，避免Windows上的依赖问题。

## 使用方法

### 基本使用

```bash
python crawler.py
```

爬虫会自动：
1. 从基础URL开始爬取
2. 下载所有链接的页面
3. 下载页面中的图片
4. 将每个页面转换为PDF
5. 按分类组织到不同文件夹

### 代理配置

如果需要使用代理访问网站，有以下几种方式：

**方式1：在代码中配置**
编辑 `crawler.py` 的 `main()` 函数：
```python
crawler = WebPathCrawler(
    base_url=base_url,
    output_dir="output",
    proxy="http://127.0.0.1:7890",  # 你的代理地址
    use_proxy=True
)
```

**方式2：使用环境变量**
```bash
# Windows PowerShell
$env:HTTP_PROXY="http://127.0.0.1:7890"
$env:HTTPS_PROXY="http://127.0.0.1:7890"
python crawler.py

# Windows CMD
set HTTP_PROXY=http://127.0.0.1:7890
set HTTPS_PROXY=http://127.0.0.1:7890
python crawler.py
```

**方式3：禁用代理**
如果系统设置了代理但不想使用，在代码中设置：
```python
crawler = WebPathCrawler(
    base_url=base_url,
    output_dir="output",
    use_proxy=False  # 禁用代理
)
```

### 输出结构

```
output/
├── pdfs/            # 生成的PDF文件，按分类组织
│   ├── GENERAL/
│   │   ├── index.pdf
│   │   └── ...
│   ├── ORGAN/
│   │   └── ...
│   └── ...
├── crawler.log          # 运行日志
├── visited_urls.txt     # 已访问的URL列表（用于断点续传）
├── pending_urls.txt     # 待爬取的URL队列（用于断点续传）
├── url_to_pdf.txt      # URL到PDF路径的映射（用于断点续传）
└── failed_urls.txt     # 失败的URL列表（如果有）
```

### 断点续传功能

爬虫具备完整的断点续传功能：

1. **自动保存进度**：
   - 每爬取10个页面自动保存一次进度
   - 程序正常结束或异常退出时也会保存进度

2. **自动恢复进度**：
   - 程序启动时自动加载之前已访问的URL
   - 自动跳过已存在的PDF文件
   - 从上次中断的地方继续爬取

3. **进度文件**：
   - `visited_urls.txt`: 记录所有已访问的URL
   - `pending_urls.txt`: 记录待爬取的URL队列（**新增**）
   - `url_to_pdf.txt`: 记录URL到PDF文件的映射关系

4. **完整的队列恢复**：
   - 不仅保存已访问的URL，还保存待爬取的URL队列
   - 程序重启后，从上次中断的地方继续爬取
   - 无需重新发现链接，直接继续未完成的爬取任务

**使用方式**：
- 如果程序中断，直接重新运行 `python crawler.py` 即可
- 爬虫会自动恢复待爬取的URL队列，从上次中断的地方继续
- 自动检测已存在的PDF文件，跳过已爬取的页面
- 无需任何额外配置，完全自动化

## 配置选项

可以在`crawler.py`的`main()`函数中修改：

- `base_url`: 起始URL
- `output_dir`: 输出目录
- `max_pages`: 最大爬取页面数（用于测试）

## 注意事项

1. **遵守网站robots.txt**: 请确保遵守网站的爬取规则
2. **请求频率**: 代码中已设置1秒延迟，避免对服务器造成压力
3. **存储空间**: 确保有足够的磁盘空间存储所有内容
4. **网络稳定性**: 建议在网络稳定的环境下运行

## 故障排除

### Playwright安装问题

如果遇到Playwright相关错误：

1. **确保已安装浏览器**：
```bash
playwright install chromium
```

2. **如果网络问题无法下载浏览器**，可以手动下载或使用代理

### 代理相关问题

1. **无法连接网站**：检查是否需要代理，或代理配置是否正确
2. **代理连接失败**：确认代理地址和端口是否正确，代理服务是否运行
3. **想禁用系统代理**：在代码中设置 `use_proxy=False`

### 图片路径问题

如果PDF中图片不显示，检查：
1. 图片是否正确下载到`images/`目录
2. 文件路径是否正确（Windows路径格式）

### 内存问题

如果网站很大，可以：
1. 设置`max_pages`限制
2. 分批运行爬虫
3. 增加系统内存

## 许可证

本项目仅供学习和研究使用。请遵守WebPath网站的版权和使用条款。

