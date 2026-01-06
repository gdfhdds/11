#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WebPath医疗数据集爬虫系统
爬取网站所有内容，包括网页和图片，并转换为PDF格式
"""

import os
import re
import time
import logging
from urllib.parse import urljoin, urlparse, unquote
from pathlib import Path
from typing import Set, Dict, List, Optional
from collections import deque
import hashlib

import requests
from bs4 import BeautifulSoup

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('crawler.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 尝试导入Playwright
try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False
    logger.warning("Playwright未安装，将使用备用方案")


class WebPathCrawler:
    """WebPath网站爬虫类"""
    
    def __init__(self, base_url: str, output_dir: str = "output", proxy: Optional[str] = None, use_proxy: bool = True):
        """
        初始化爬虫
        
        Args:
            base_url: 基础URL
            output_dir: 输出目录
            proxy: 代理地址，格式如 'http://127.0.0.1:7890' 或 'socks5://127.0.0.1:1080'
                   如果为None，将从环境变量读取（HTTP_PROXY, HTTPS_PROXY）
            use_proxy: 是否使用代理，如果为False则禁用代理
        """
        self.base_url = base_url.rstrip('/')
        self.domain = urlparse(base_url).netloc
        self.output_dir = Path(output_dir)
        self.visited_urls: Set[str] = set()
        self.failed_urls: Set[str] = set()
        self.url_queue = deque([base_url])
        
        # 配置代理
        self.proxy = None
        if use_proxy:
            if proxy:
                self.proxy = proxy
            else:
                # 从环境变量读取
                self.proxy = os.environ.get('HTTP_PROXY') or os.environ.get('HTTPS_PROXY')
                if self.proxy:
                    logger.info(f"从环境变量读取代理: {self.proxy}")
        
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
        
        # 设置代理
        if self.proxy:
            self.session.proxies = {
                'http': self.proxy,
                'https': self.proxy
            }
            logger.info(f"使用代理: {self.proxy}")
        else:
            # 完全禁用代理（包括系统代理）
            self.session.proxies = {
                'http': None,
                'https': None
            }
            # 禁用环境变量中的代理（临时）
            self.session.trust_env = False
            logger.info("已禁用代理（包括系统代理）")
        
        # 创建输出目录
        self.output_dir.mkdir(exist_ok=True)
        self.pdfs_dir = self.output_dir / "pdfs"
        self.pdfs_dir.mkdir(exist_ok=True)
        
        # 进度文件路径
        self.progress_file = self.output_dir / "progress.txt"
        self.visited_urls_file = self.output_dir / "visited_urls.txt"
        self.url_to_pdf_file = self.output_dir / "url_to_pdf.txt"  # URL到PDF路径的映射
        self.pending_urls_file = self.output_dir / "pending_urls.txt"  # 待爬取的URL队列
        
        # 加载之前的进度（断点续传）
        self._load_progress()
        
        # 初始化 Playwright（延迟加载）
        self._playwright = None
        self._browser = None
        self._init_playwright()
        
        # 统计信息
        self.stats = {
            'pages_crawled': 0,
            'pdfs_created': 0,
            'errors': 0,
            'links_found': 0
        }
    
    def _load_progress(self):
        """加载之前的进度（断点续传）"""
        # 从文件加载已访问的URL
        if self.visited_urls_file.exists():
            try:
                with open(self.visited_urls_file, 'r', encoding='utf-8') as f:
                    loaded_urls = {line.strip() for line in f if line.strip()}
                self.visited_urls.update(loaded_urls)
                logger.info(f"从文件加载了 {len(loaded_urls)} 个已访问的URL")
            except Exception as e:
                logger.warning(f"加载进度文件失败: {e}")
        
        # 从URL到PDF映射文件加载
        if self.url_to_pdf_file.exists():
            try:
                with open(self.url_to_pdf_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        parts = line.split('|', 1)
                        if len(parts) == 2:
                            url, pdf_path = parts
                            # 如果PDF文件存在，添加到已访问列表
                            if Path(pdf_path).exists():
                                self.visited_urls.add(url)
            except Exception as e:
                logger.warning(f"加载URL映射文件失败: {e}")
        
        # 加载待爬取的URL队列
        if self.pending_urls_file.exists():
            try:
                with open(self.pending_urls_file, 'r', encoding='utf-8') as f:
                    pending_urls = [line.strip() for line in f if line.strip()]
                    # 过滤掉已访问的URL
                    pending_urls = [url for url in pending_urls if url not in self.visited_urls]
                    if pending_urls:
                        self.url_queue.extend(pending_urls)
                        logger.info(f"从文件恢复了 {len(pending_urls)} 个待爬取的URL")
            except Exception as e:
                logger.warning(f"加载待爬取队列失败: {e}")
        
        logger.info(f"断点续传：共恢复 {len(self.visited_urls)} 个已访问的URL，{len(self.url_queue)} 个待爬取的URL")
    
    def _save_progress(self):
        """保存当前进度"""
        try:
            # 保存已访问的URL
            with open(self.visited_urls_file, 'w', encoding='utf-8') as f:
                for url in sorted(self.visited_urls):
                    f.write(f"{url}\n")
            
            # 保存待爬取的URL队列
            with open(self.pending_urls_file, 'w', encoding='utf-8') as f:
                for url in self.url_queue:
                    if url not in self.visited_urls:  # 只保存未访问的
                        f.write(f"{url}\n")
        except Exception as e:
            logger.warning(f"保存进度失败: {e}")
    
    def _save_url_to_pdf_mapping(self, url: str, pdf_path: str):
        """保存URL到PDF路径的映射"""
        try:
            with open(self.url_to_pdf_file, 'a', encoding='utf-8') as f:
                f.write(f"{url}|{pdf_path}\n")
        except Exception as e:
            logger.warning(f"保存URL映射失败: {e}")
    
    def _init_playwright(self):
        """初始化Playwright浏览器"""
        if not PLAYWRIGHT_AVAILABLE:
            logger.warning("Playwright未安装，将使用备用PDF生成方案")
            return
        
        try:
            self._playwright = sync_playwright().start()
            
            # 配置浏览器启动选项
            launch_options = {
                'headless': True
            }
            
            # 如果设置了代理，配置代理
            if self.proxy:
                # 解析代理URL
                parsed_proxy = urlparse(self.proxy)
                launch_options['proxy'] = {
                    'server': f"{parsed_proxy.scheme}://{parsed_proxy.netloc}"
                }
                logger.info(f"Playwright使用代理: {self.proxy}")
            else:
                # 明确禁用代理（不设置proxy参数即可）
                logger.info("Playwright已禁用代理")
            
            self._browser = self._playwright.chromium.launch(**launch_options)
            logger.info("Playwright浏览器已启动")
        except Exception as e:
            logger.warning(f"Playwright初始化失败: {e}，将使用备用方案")
            self._playwright = None
            self._browser = None
    
        
    def is_valid_url(self, url: str) -> bool:
        """检查URL是否有效（属于目标网站）"""
        if not url:
            return False
        
        # 处理相对URL
        if url.startswith('#'):
            return False
        
        parsed = urlparse(url)
        
        # 只爬取同域名或相对路径
        if parsed.netloc and parsed.netloc != self.domain:
            return False
        
        # 排除非HTTP(S)协议
        if parsed.scheme and parsed.scheme not in ['http', 'https', '']:
            return False
        
        # 排除常见非HTML文件
        excluded_extensions = ['.pdf', '.zip', '.exe', '.dll', '.js', '.css']
        if any(url.lower().endswith(ext) for ext in excluded_extensions):
            return False
        
        return True
    
    def normalize_url(self, url: str, base: str = None) -> str:
        """规范化URL"""
        if base:
            url = urljoin(base, url)
        
        # 移除fragment
        parsed = urlparse(url)
        normalized = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        if parsed.query:
            normalized += f"?{parsed.query}"
        
        return normalized.rstrip('/')
    
    def get_url_hash(self, url: str) -> str:
        """生成URL的哈希值用于文件命名"""
        return hashlib.md5(url.encode('utf-8')).hexdigest()[:12]
    
    def get_category_from_url(self, url: str) -> str:
        """从URL提取分类信息"""
        parsed = urlparse(url)
        path_parts = [p for p in parsed.path.split('/') if p]
        
        if not path_parts:
            return "root"
        
        # 根据路径结构分类
        if len(path_parts) >= 2:
            return path_parts[0]  # 使用第一级目录作为分类
        elif len(path_parts) == 1:
            filename = path_parts[0].replace('.html', '').replace('.htm', '')
            return filename[:20]  # 使用文件名作为分类
        
        return "other"
    
    def sanitize_filename(self, filename: str) -> str:
        """清理文件名，移除非法字符"""
        # 移除或替换非法字符
        filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
        filename = unquote(filename)  # URL解码
        # 限制长度
        if len(filename) > 200:
            filename = filename[:200]
        return filename
    
    def path_to_file_url(self, file_path: str) -> str:
        """将文件路径转换为file:// URL格式"""
        abs_path = os.path.abspath(file_path)
        # Windows路径需要特殊处理
        if os.name == 'nt':
            # 移除盘符前的反斜杠，添加三个斜杠
            abs_path = abs_path.replace('\\', '/')
            if abs_path[1] == ':':
                # C:/path -> file:///C:/path
                return f"file:///{abs_path}"
            else:
                return f"file://{abs_path}"
        else:
            # Unix系统
            return f"file://{abs_path}"
    
    def download_image(self, img_url: str, referer: str = None) -> Optional[str]:
        """下载图片并返回本地路径"""
        try:
            img_url = self.normalize_url(img_url, referer)
            
            if not self.is_valid_url(img_url):
                return None
            
            # 检查是否已下载
            img_hash = self.get_url_hash(img_url)
            img_ext = os.path.splitext(urlparse(img_url).path)[1] or '.jpg'
            local_path = self.images_dir / f"{img_hash}{img_ext}"
            
            if local_path.exists():
                return str(local_path)
            
            # 下载图片
            headers = self.session.headers.copy()
            if referer:
                headers['Referer'] = referer
            
            response = self.session.get(img_url, headers=headers, timeout=30, stream=True)
            response.raise_for_status()
            
            # 保存图片
            with open(local_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    f.write(chunk)
            
            self.stats['images_downloaded'] += 1
            logger.info(f"下载图片: {img_url}")
            return str(local_path)
            
        except Exception as e:
            logger.warning(f"下载图片失败 {img_url}: {e}")
            return None
    
    def process_html(self, html_content: str, page_url: str) -> str:
        """处理HTML内容，将相对URL转换为绝对URL（图片不单独下载，直接嵌入PDF）"""
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # 处理所有图片 - 将相对URL转换为绝对URL，不下载
        for img in soup.find_all('img'):
            src = img.get('src')
            if not src:
                continue
            
            # 转换为绝对URL
            absolute_url = self.normalize_url(src, page_url)
            img['src'] = absolute_url
        
        # 处理背景图片
        for element in soup.find_all(style=True):
            style = element['style']
            # 查找url(...)中的图片
            urls = re.findall(r'url\(["\']?([^"\']+)["\']?\)', style)
            for url in urls:
                # 转换为绝对URL
                absolute_url = self.normalize_url(url, page_url)
                style = style.replace(url, absolute_url)
                element['style'] = style
        
        # 处理CSS中的图片链接
        for link in soup.find_all('link', rel='stylesheet'):
            href = link.get('href')
            if href:
                absolute_href = self.normalize_url(href, page_url)
                link['href'] = absolute_href
        
        return str(soup)
    
    def html_to_pdf(self, page_url: str, output_path: str):
        """将网页转换为PDF（直接访问URL，图片自动加载）"""
        try:
            if self._browser:
                # 使用Playwright直接访问URL生成PDF（图片会自动加载）
                page = self._browser.new_page()
                
                try:
                    # 访问页面，等待所有资源加载完成
                    page.goto(page_url, wait_until='networkidle', timeout=60000)
                    
                    # 等待页面完全加载
                    page.wait_for_timeout(2000)  # 额外等待2秒确保图片加载
                    
                    # 生成PDF
                    page.pdf(
                        path=output_path,
                        format='A4',
                        margin={
                            'top': '2cm',
                            'right': '2cm',
                            'bottom': '2cm',
                            'left': '2cm'
                        },
                        print_background=True
                    )
                finally:
                    page.close()
            else:
                # 备用方案：使用requests获取HTML，然后用xhtml2pdf
                try:
                    response = self.session.get(page_url, timeout=30)
                    response.raise_for_status()
                    html_content = response.text
                    
                    from xhtml2pdf import pisa
                    from io import BytesIO
                    
                    # 创建PDF
                    result_file = open(output_path, "w+b")
                    pdf = pisa.pisaDocument(BytesIO(html_content.encode('utf-8')), result_file)
                    result_file.close()
                    
                    if pdf.err:
                        raise Exception(f"PDF生成错误: {pdf.err}")
                except ImportError:
                    # 如果xhtml2pdf也不可用，保存HTML文件
                    html_path = output_path.replace('.pdf', '.html')
                    with open(html_path, 'w', encoding='utf-8') as f:
                        f.write(html_content)
                    logger.warning(f"无法生成PDF，已保存HTML文件: {html_path}")
                    return
            
            self.stats['pdfs_created'] += 1
            logger.info(f"生成PDF: {output_path}")
            
        except Exception as e:
            logger.error(f"PDF转换失败 {output_path}: {e}")
            raise
    
    def extract_links(self, html_content: str, base_url: str) -> List[str]:
        """从HTML中提取所有链接"""
        soup = BeautifulSoup(html_content, 'html.parser')
        links = []
        
        # 提取所有a标签的href
        for a in soup.find_all('a', href=True):
            href = a['href']
            # 跳过锚点链接
            if href.startswith('#'):
                continue
            normalized = self.normalize_url(href, base_url)
            if self.is_valid_url(normalized) and normalized not in self.visited_urls:
                links.append(normalized)
        
        # 提取frame和iframe中的链接
        for frame in soup.find_all(['frame', 'iframe'], src=True):
            src = frame.get('src')
            if src:
                normalized = self.normalize_url(src, base_url)
                if self.is_valid_url(normalized) and normalized not in self.visited_urls:
                    links.append(normalized)
        
        return links
    
    def crawl_page(self, url: str) -> bool:
        """爬取单个页面"""
        if url in self.visited_urls:
            return True
        
        try:
            logger.info(f"爬取页面: {url}")
            
            # 下载页面
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            
            # 检查是否是HTML
            content_type = response.headers.get('Content-Type', '').lower()
            if 'html' not in content_type:
                logger.warning(f"跳过非HTML内容: {url} ({content_type})")
                return False
            
            html_content = response.text
            
            # 提取链接（在生成PDF之前提取，确保所有链接都被发现）
            links = self.extract_links(html_content, url)
            new_links_count = 0
            for link in links:
                if link not in self.visited_urls and link not in self.url_queue:
                    self.url_queue.append(link)
                    new_links_count += 1
            
            if new_links_count > 0:
                self.stats['links_found'] += new_links_count
                logger.info(f"发现 {new_links_count} 个新链接，待爬取总数: {len(self.url_queue)}")
            
            # 生成PDF（直接使用URL，图片会自动加载）
            category = self.get_category_from_url(url)
            category_dir = self.pdfs_dir / self.sanitize_filename(category)
            category_dir.mkdir(exist_ok=True)
            
            # 生成文件名
            parsed = urlparse(url)
            filename = parsed.path.split('/')[-1] or 'index'
            filename = self.sanitize_filename(filename.replace('.html', '').replace('.htm', ''))
            if not filename:
                filename = self.get_url_hash(url)
            
            pdf_path = category_dir / f"{filename}.pdf"
            
            # 如果PDF已存在，跳过
            if pdf_path.exists():
                logger.info(f"PDF已存在，跳过: {pdf_path}")
                # 即使PDF已存在，也标记为已访问
                self.visited_urls.add(url)
                self.stats['pages_crawled'] += 1
            else:
                # 直接使用URL生成PDF，图片会自动加载
                self.html_to_pdf(url, str(pdf_path))
                self.visited_urls.add(url)
                self.stats['pages_crawled'] += 1
                
                # 保存URL到PDF的映射
                self._save_url_to_pdf_mapping(url, str(pdf_path))
                
                # 每10个页面保存一次进度
                if self.stats['pages_crawled'] % 10 == 0:
                    self._save_progress()
                    logger.info(f"进度已保存（已爬取 {self.stats['pages_crawled']} 个页面，待爬取 {len(self.url_queue)} 个URL）")
            
            # 避免请求过快
            time.sleep(1)
            
            return True
            
        except Exception as e:
            error_str = str(e)
            # 检测代理错误
            if 'proxy' in error_str.lower() or 'ProxyError' in str(type(e).__name__):
                # 如果是因为代理失败，尝试禁用代理重试一次
                if self.proxy or self.session.trust_env:
                    logger.warning(f"检测到代理错误，尝试禁用代理后重试: {url}")
                    # 临时禁用代理
                    old_proxy = self.proxy
                    old_trust_env = self.session.trust_env
                    self.proxy = None
                    self.session.proxies = {'http': None, 'https': None}
                    self.session.trust_env = False
                    
                    try:
                        # 重试一次
                        response = self.session.get(url, timeout=30)
                        response.raise_for_status()
                        html_content = response.text
                        
                        # 提取链接
                        links = self.extract_links(html_content, url)
                        for link in links:
                            if link not in self.visited_urls and link not in self.url_queue:
                                self.url_queue.append(link)
                        
                        # 生成PDF
                        category = self.get_category_from_url(url)
                        category_dir = self.pdfs_dir / self.sanitize_filename(category)
                        category_dir.mkdir(exist_ok=True)
                        
                        parsed = urlparse(url)
                        filename = parsed.path.split('/')[-1] or 'index'
                        filename = self.sanitize_filename(filename.replace('.html', '').replace('.htm', ''))
                        if not filename:
                            filename = self.get_url_hash(url)
                        
                        pdf_path = category_dir / f"{filename}.pdf"
                        
                        if not pdf_path.exists():
                            self.html_to_pdf(url, str(pdf_path))
                            self._save_url_to_pdf_mapping(url, str(pdf_path))
                        
                        self.visited_urls.add(url)
                        self.stats['pages_crawled'] += 1
                        logger.info(f"禁用代理后重试成功: {url}")
                        
                        # 恢复代理设置（如果需要）
                        self.proxy = old_proxy
                        self.session.trust_env = old_trust_env
                        if old_proxy:
                            self.session.proxies = {'http': old_proxy, 'https': old_proxy}
                        
                        return True
                    except Exception as retry_error:
                        # 恢复代理设置
                        self.proxy = old_proxy
                        self.session.trust_env = old_trust_env
                        if old_proxy:
                            self.session.proxies = {'http': old_proxy, 'https': old_proxy}
                        logger.error(f"禁用代理后重试仍然失败 {url}: {retry_error}")
            
            logger.error(f"爬取页面失败 {url}: {e}")
            self.failed_urls.add(url)
            self.stats['errors'] += 1
            return False
    
    def crawl(self, max_pages: Optional[int] = None, retry_failed: bool = True, max_retries: int = 3):
        """
        开始爬取
        
        Args:
            max_pages: 最大爬取页面数，None表示无限制
            retry_failed: 是否重试失败的URL
            max_retries: 最大重试次数
        """
        logger.info(f"开始爬取网站: {self.base_url}")
        logger.info(f"输出目录: {self.output_dir}")
        logger.info(f"递归爬取所有链接...")
        
        start_time = time.time()
        retry_count = 0
        
        # 记录初始状态
        initial_visited = len(self.visited_urls)
        if initial_visited > 0:
            logger.info(f"断点续传：已恢复 {initial_visited} 个已访问的URL")
        
        while self.url_queue:
            if max_pages and self.stats['pages_crawled'] >= max_pages:
                logger.info(f"达到最大页面数限制: {max_pages}")
                break
            
            url = self.url_queue.popleft()
            success = self.crawl_page(url)
            
            # 如果失败且允许重试，将URL重新加入队列
            if not success and retry_failed and retry_count < max_retries:
                if url not in self.visited_urls:  # 只有未成功访问的才重试
                    self.url_queue.append(url)
                    retry_count += 1
                    logger.info(f"重试失败URL (第{retry_count}次): {url}")
                    time.sleep(3)  # 重试前等待更长时间
                else:
                    retry_count = 0  # 重置重试计数
            else:
                retry_count = 0
        
        # 如果还有失败的URL，尝试最后一次重试
        if retry_failed and self.failed_urls:
            logger.info(f"尝试重试 {len(self.failed_urls)} 个失败的URL...")
            failed_list = list(self.failed_urls)
            self.failed_urls.clear()
            for url in failed_list:
                if url not in self.visited_urls:
                    self.crawl_page(url)
                    time.sleep(2)
        
        elapsed_time = time.time() - start_time
        
        # 打印统计信息
        logger.info("=" * 60)
        logger.info("爬取完成！")
        logger.info(f"总耗时: {elapsed_time:.2f}秒")
        logger.info(f"爬取页面数: {self.stats['pages_crawled']}")
        logger.info(f"生成PDF数: {self.stats['pdfs_created']}")
        logger.info(f"发现链接数: {self.stats['links_found']}")
        logger.info(f"失败页面数: {self.stats['errors']}")
        logger.info(f"已访问URL数: {len(self.visited_urls)}")
        logger.info(f"失败URL数: {len(self.failed_urls)}")
        logger.info("=" * 60)
        
        # 保存最终进度
        self._save_progress()
        logger.info("进度已保存")
        
        # 保存失败URL列表
        if self.failed_urls:
            failed_file = self.output_dir / "failed_urls.txt"
            with open(failed_file, 'w', encoding='utf-8') as f:
                for url in sorted(self.failed_urls):
                    f.write(f"{url}\n")
            logger.info(f"失败URL列表已保存到: {failed_file}")
        
        # 清理资源
        self.cleanup()
    
    def cleanup(self):
        """清理资源"""
        if self._browser:
            try:
                self._browser.close()
                logger.info("浏览器已关闭")
            except Exception as e:
                logger.warning(f"关闭浏览器时出错: {e}")
        if self._playwright:
            try:
                self._playwright.stop()
                logger.info("Playwright已停止")
            except Exception as e:
                logger.warning(f"停止Playwright时出错: {e}")


def main():
    """主函数"""
    base_url = "https://webpath.med.utah.edu/webpath.html#MENU"
    
    # 移除fragment，从实际页面开始
    base_url = base_url.split('#')[0]
    
    # 代理配置说明：
    # 1. 如果需要使用代理，可以设置 proxy 参数，例如：
    #    proxy="http://127.0.0.1:7890" 或 proxy="socks5://127.0.0.1:1080"
    # 2. 如果不想使用代理，设置 use_proxy=False
    # 3. 如果不设置，将从环境变量 HTTP_PROXY 或 HTTPS_PROXY 读取
    # 4. 如果环境变量也没有，则不使用代理
    
    crawler = WebPathCrawler(
        base_url=base_url,
        output_dir="output",
        proxy=None,  # 设置为代理地址，如 "http://127.0.0.1:7890"，或 None 使用环境变量
        use_proxy=False  # 设置为 False 禁用代理，True 则使用代理（从参数或环境变量）
    )
    
    # 开始爬取（可以设置max_pages限制测试）
    # max_pages=None 表示爬取所有页面
    # retry_failed=True 表示会重试失败的URL
    crawler.crawl(max_pages=None, retry_failed=True, max_retries=3)


if __name__ == "__main__":
    main()

