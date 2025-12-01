"""
BibTeX 检索模块
负责与外部学术 API (如 CrossRef 和 Google Scholar) 交互，根据查询字符串检索并返回原始的 BibTeX 字符串。
"""

import requests
import time
import re
from habanero import Crossref

# 尝试导入 scholarly，如果失败则设为 None
try:
    from scholarly import scholarly
    HAS_SCHOLARLY = True
except ImportError:
    HAS_SCHOLARLY = False
    print("警告：scholarly 库未安装，将仅使用 CrossRef 进行检索")


def extract_key_info(query_string):
    """
    从查询字符串中提取关键信息（标题、作者、年份、卷期页等）以改进检索和验证。
    
    参数:
        query_string (str): 原始查询字符串
        
    返回:
        dict: 包含提取的信息
    """
    info = {
        'title': '',
        'authors': [],
        'year': '',
        'journal': '',
        'volume': '',
        'number': '',
        'pages': '',
        'raw': query_string
    }
    
    # 尝试提取年份（4位数字）
    year_match = re.search(r'\b(19|20)\d{2}\b', query_string)
    if year_match:
        info['year'] = year_match.group()
    
    # 尝试提取作者（通常在最前面，格式为 "姓 名首字母" 或 "姓, 名"）
    # 匹配模式：开头的几个单词，可能是作者名
    author_pattern = r'^([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)(?:\s*,\s*|\s+)([A-Z](?:\s+[A-Z])*)?'
    author_match = re.match(author_pattern, query_string)
    if author_match:
        # 提取可能的作者部分
        potential_authors = query_string.split('.')[0] if '.' in query_string else query_string.split(',')[0]
        # 分割作者（通常用逗号或 "et al" 分隔）
        authors_part = potential_authors.split('et al')[0].strip()
        if ',' in authors_part:
            info['authors'] = [a.strip() for a in authors_part.split(',')[:3]]
        else:
            # 尝试按空格分割，取前几个单词作为作者
            words = authors_part.split()
            if len(words) >= 2:
                info['authors'] = [' '.join(words[:2])]
    
    # 提取标题（通常在作者和年份之间，或第一个句子）
    # 简单策略：取第一个句子的主要部分
    parts = re.split(r'[.,]\s+', query_string)
    if len(parts) > 1:
        # 跳过作者部分，取标题部分
        for i, part in enumerate(parts):
            if len(part) > 20 and not re.match(r'^\d+', part):  # 标题通常较长且不以数字开头
                info['title'] = part
                break
    
    # 提取期刊名（通常在标题后，年份前）
    journal_patterns = [
        r'\.\s+([A-Z][^,]+?),\s+\d{4}',  # 标题后，年份前
        r'([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*),\s+\d{4}'  # 期刊名，年份
    ]
    for pattern in journal_patterns:
        match = re.search(pattern, query_string)
        if match:
            info['journal'] = match.group(1)
            break
    
    # 提取卷、期、页码信息
    # 格式：年份, 卷(期): 页码 或 年份, 卷: 页码 或 年份: 页码
    # 匹配模式：年份后跟卷期页信息
    volume_patterns = [
        r',\s+(\d+)\((\d+)\):\s*([\d\-]+)',  # 年份, 卷(期): 页码
        r',\s+(\d+):\s*([\d\-]+)',  # 年份, 卷: 页码
        r':\s*([\d\-]+)',  # 年份: 页码（无卷期）
    ]
    
    for pattern in volume_patterns:
        match = re.search(pattern, query_string)
        if match:
            if len(match.groups()) == 3:  # 卷(期): 页码
                info['volume'] = match.group(1)
                info['number'] = match.group(2)
                info['pages'] = match.group(3)
            elif len(match.groups()) == 2:  # 卷: 页码
                info['volume'] = match.group(1)
                info['pages'] = match.group(2)
            elif len(match.groups()) == 1:  # 仅页码
                info['pages'] = match.group(1)
            break
    
    # 如果没有匹配到，尝试更简单的模式：年份后的数字
    if not info['volume'] and not info['pages']:
        # 匹配：年份, 数字(数字): 数字-数字
        simple_pattern = r',\s+(\d+)\((\d+)\):\s*(\d+)'  # 年份, 卷(期): 页码
        match = re.search(simple_pattern, query_string)
        if match:
            info['volume'] = match.group(1)
            info['number'] = match.group(2)
            info['pages'] = match.group(3)
    
    return info


def search_crossref(query_string, key_info=None, max_retries=2):
    """
    使用 CrossRef API 检索文献，带重试机制。
    
    参数:
        query_string (str): 查询字符串
        key_info (dict): 提取的关键信息
        max_retries (int): 最大重试次数（默认2次）
        
    返回:
        str: BibTeX 字符串，如果失败则返回 None
    """
    cr = Crossref()
    
    # 构建更精确的查询
    if key_info and key_info.get('title'):
        # 优先使用标题搜索
        search_query = key_info['title']
    else:
        search_query = query_string
    
    # 重试逻辑
    for attempt in range(max_retries + 1):
        try:
            # 执行搜索
            results = cr.works(query=search_query, limit=3)  # 获取前3个结果以便选择最佳匹配
            
            if results and 'message' in results and 'items' in results['message']:
                items = results['message']['items']
                if items and len(items) > 0:
                    # 如果有年份信息，尝试匹配年份
                    if key_info and key_info.get('year'):
                        target_year = key_info['year']
                        for item in items:
                            work = item
                            # 检查年份是否匹配
                            published_date = work.get('published-print', {}) or work.get('published-online', {})
                            if published_date and 'date-parts' in published_date:
                                year = str(published_date['date-parts'][0][0])
                                if year == target_year:
                                    bibtex = convert_crossref_to_bibtex(work)
                                    if bibtex:
                                        return bibtex
                    
                    # 如果没有年份匹配或没有年份信息，使用第一个结果
                    work = items[0]
                    bibtex = convert_crossref_to_bibtex(work)
                    return bibtex
            
            return None
            
        except Exception as e:
            error_msg = str(e).lower()
            error_type = type(e).__name__.lower()
            # 检查是否是超时相关的异常
            is_timeout = ('timeout' in error_msg or 'timed out' in error_msg or 
                         'read operation timed out' in error_msg or
                         'timeout' in error_type)
            
            if attempt < max_retries:
                wait_time = (attempt + 1) * 2  # 递增等待时间：2秒、4秒
                if is_timeout:
                    print(f"  CrossRef 超时，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                else:
                    print(f"  CrossRef 检索出错，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                time.sleep(wait_time)
            else:
                if is_timeout:
                    print(f"  CrossRef 检索超时（已重试{max_retries}次）")
                else:
                    print(f"  CrossRef 检索出错：{e}")
                return None
    
    return None


def search_google_scholar(query_string, key_info=None, max_retries=2):
    """
    使用 Google Scholar 检索文献，带重试机制。
    
    参数:
        query_string (str): 查询字符串
        key_info (dict): 提取的关键信息
        max_retries (int): 最大重试次数（默认2次）
        
    返回:
        str: BibTeX 字符串，如果失败则返回 None
    """
    if not HAS_SCHOLARLY:
        return None
    
    # 构建查询
    if key_info and key_info.get('title'):
        search_query = key_info['title']
    else:
        search_query = query_string
    
    # 重试逻辑
    for attempt in range(max_retries + 1):
        try:
            # 搜索
            search_query_obj = scholarly.search_pubs(search_query)
            
            # 获取第一个结果
            try:
                pub = next(search_query_obj)
                
                # 获取完整信息
                pub_filled = scholarly.fill(pub)
                
                # 转换为 BibTeX
                bibtex = convert_scholar_to_bibtex(pub_filled)
                return bibtex
                
            except StopIteration:
                return None
            except Exception as e:
                error_msg = str(e).lower()
                is_timeout = ('timeout' in error_msg or 'timed out' in error_msg)
                
                if attempt < max_retries:
                    wait_time = (attempt + 1) * 2
                    if is_timeout:
                        print(f"  Google Scholar 超时，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                    else:
                        print(f"  Google Scholar 检索出错，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                    time.sleep(wait_time)
                else:
                    if is_timeout:
                        print(f"  Google Scholar 检索超时（已重试{max_retries}次）")
                    else:
                        print(f"  Google Scholar 检索出错：{e}")
                    return None
                
        except Exception as e:
            error_msg = str(e).lower()
            is_timeout = ('timeout' in error_msg or 'timed out' in error_msg)
            
            if attempt < max_retries:
                wait_time = (attempt + 1) * 2
                if is_timeout:
                    print(f"  Google Scholar 超时，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                else:
                    print(f"  Google Scholar 检索出错，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                time.sleep(wait_time)
            else:
                if is_timeout:
                    print(f"  Google Scholar 检索超时（已重试{max_retries}次）")
                else:
                    print(f"  Google Scholar 检索出错：{e}")
                return None
    
    return None


def search_and_retrieve_bibtex(query_string, return_key_info=False):
    """
    根据查询字符串检索 BibTeX 记录。
    优先使用 CrossRef，如果失败则尝试 Google Scholar。
    
    参数:
        query_string (str): 文献查询字符串
        return_key_info (bool): 是否同时返回提取的关键信息
        
    返回:
        str 或 tuple: 如果 return_key_info=False，返回 BibTeX 字符串；否则返回 (bibtex, key_info)
    """
    if not query_string or not query_string.strip():
        return None if not return_key_info else (None, None)
    
    # 提取关键信息以改进检索
    key_info = extract_key_info(query_string)
    
    # 首先尝试 CrossRef
    print(f"  尝试 CrossRef...")
    bibtex = search_crossref(query_string, key_info)
    if bibtex:
        print(f"  ✓ CrossRef 检索成功")
        if return_key_info:
            return bibtex, key_info
        return bibtex
    
    # 如果 CrossRef 失败，尝试 Google Scholar
    if HAS_SCHOLARLY:
        print(f"  尝试 Google Scholar...")
        bibtex = search_google_scholar(query_string, key_info)
        if bibtex:
            print(f"  ✓ Google Scholar 检索成功")
            if return_key_info:
                return bibtex, key_info
            return bibtex
    
    print(f"  ✗ 所有检索源均失败")
    if return_key_info:
        return None, key_info
    return None

def batch_keyword_search(keyword, required_count, max_retries=2):
    """
    根据关键词进行批量搜索，返回指定数量的文献 BibTeX 记录。
    
    参数:
        keyword (str): 搜索关键词
        required_count (int): 要求返回的文献数量
        max_retries (int): 每个检索的最大重试次数
        
    返回:
        list: BibTeX 字符串列表，如果检索失败则返回空列表
    """
    if not keyword or not keyword.strip():
        return []
    
    bibtex_list = []
    
    try:
        # 优先使用 CrossRef 进行批量搜索
        cr = Crossref()
        
        print(f"正在搜索关键词：{keyword}")
        print(f"目标数量：{required_count} 条")
        
        # 执行搜索，获取更多结果以便筛选
        search_limit = min(required_count * 2, 50)  # 获取更多结果以便筛选
        
        for attempt in range(max_retries + 1):
            try:
                results = cr.works(query=keyword, limit=search_limit, sort='relevance')
                
                if results and 'message' in results and 'items' in results['message']:
                    items = results['message']['items']
                    
                    for item in items[:required_count]:  # 只取前 required_count 个
                        bibtex = convert_crossref_to_bibtex(item)
                        if bibtex:
                            bibtex_list.append(bibtex)
                            if len(bibtex_list) >= required_count:
                                break
                    
                    print(f"✓ 成功检索到 {len(bibtex_list)} 条文献")
                    return bibtex_list
                
                # 如果没有结果，尝试 Google Scholar
                break
                
            except Exception as e:
                error_msg = str(e).lower()
                is_timeout = ('timeout' in error_msg or 'timed out' in error_msg or 
                             'read operation timed out' in error_msg)
                
                if attempt < max_retries:
                    wait_time = (attempt + 1) * 2
                    if is_timeout:
                        print(f"  CrossRef 批量搜索超时，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                    else:
                        print(f"  CrossRef 批量搜索出错，{wait_time}秒后重试 ({attempt + 1}/{max_retries})...")
                    time.sleep(wait_time)
                else:
                    print(f"  CrossRef 批量搜索失败，尝试 Google Scholar...")
                    break
        
        # 如果 CrossRef 失败或结果不足，尝试 Google Scholar
        if HAS_SCHOLARLY and len(bibtex_list) < required_count:
            print(f"尝试使用 Google Scholar 补充检索...")
            try:
                search_query_obj = scholarly.search_pubs(keyword)
                
                for i, pub in enumerate(search_query_obj):
                    if len(bibtex_list) >= required_count:
                        break
                    
                    try:
                        pub_filled = scholarly.fill(pub)
                        bibtex = convert_scholar_to_bibtex(pub_filled)
                        if bibtex:
                            bibtex_list.append(bibtex)
                    except Exception as e:
                        print(f"  处理第 {i+1} 条结果时出错：{e}")
                        continue
                
                print(f"✓ Google Scholar 补充检索完成，共 {len(bibtex_list)} 条")
                
            except Exception as e:
                print(f"  Google Scholar 批量搜索出错：{e}")
        
        if len(bibtex_list) < required_count:
            print(f"⚠ 警告：仅检索到 {len(bibtex_list)} 条文献，少于要求的 {required_count} 条")
        
        return bibtex_list
        
    except Exception as e:
        print(f"批量搜索出错：{e}")
        return bibtex_list


def convert_crossref_to_bibtex(work):
    """
    将 CrossRef 返回的工作数据转换为 BibTeX 格式字符串。
    
    参数:
        work (dict): CrossRef API 返回的工作数据
        
    返回:
        str: BibTeX 格式字符串
    """
    try:
        # 提取基本信息
        doi = work.get('DOI', '')
        title = work.get('title', [''])[0] if work.get('title') else ''
        authors = work.get('author', [])
        
        # 构建作者字符串
        author_list = []
        for author in authors:
            given = author.get('given', '')
            family = author.get('family', '')
            if given and family:
                author_list.append(f"{family}, {given}")
            elif family:
                author_list.append(family)
        
        authors_str = ' and '.join(author_list) if author_list else ''
        
        # 提取年份
        published_date = work.get('published-print', {}) or work.get('published-online', {})
        if published_date and 'date-parts' in published_date:
            year = str(published_date['date-parts'][0][0])
        else:
            year = work.get('published', {}).get('date-parts', [[None]])[0][0] if work.get('published') else ''
            year = str(year) if year else ''
        
        # 提取期刊/容器信息
        container = work.get('container-title', [''])[0] if work.get('container-title') else ''
        
        # 提取卷、期、页码
        volume = work.get('volume', '')
        issue = work.get('issue', '')
        page = work.get('page', '')
        
        # 确定条目类型
        entry_type = 'article'  # 默认为文章
        
        # 生成 BibTeX key（使用 DOI 或标题的首字母）
        if doi:
            key = doi.replace('/', '_').replace('.', '_').replace('-', '_')
        else:
            key = ''.join([w[0].upper() for w in title.split()[:3] if w]) if title else 'ref'
            key = key.replace(' ', '').replace('.', '').replace(',', '')
        
        # 构建 BibTeX 字符串
        bibtex_lines = [f"@{entry_type}{{{key},"]
        
        if authors_str:
            bibtex_lines.append(f"  author = {{{authors_str}}},")
        if title:
            bibtex_lines.append(f"  title = {{{title}}},")
        if container:
            bibtex_lines.append(f"  journal = {{{container}}},")
        if year:
            bibtex_lines.append(f"  year = {{{year}}},")
        if volume:
            bibtex_lines.append(f"  volume = {{{volume}}},")
        if issue:
            bibtex_lines.append(f"  number = {{{issue}}},")
        if page:
            bibtex_lines.append(f"  pages = {{{page}}},")
        if doi:
            bibtex_lines.append(f"  doi = {{{doi}}},")
        
        # 移除最后一行的逗号
        if bibtex_lines:
            bibtex_lines[-1] = bibtex_lines[-1].rstrip(',')
        
        bibtex_lines.append("}")
        
        return '\n'.join(bibtex_lines)
        
    except Exception as e:
        print(f"转换 BibTeX 时出错：{e}")
        return None


def convert_scholar_to_bibtex(pub):
    """
    将 Google Scholar 返回的出版物数据转换为 BibTeX 格式字符串。
    
    参数:
        pub (dict): scholarly 返回的出版物数据
        
    返回:
        str: BibTeX 格式字符串
    """
    try:
        # 提取基本信息
        title = pub.get('bib', {}).get('title', '')
        authors = pub.get('bib', {}).get('author', [])
        year = str(pub.get('bib', {}).get('pub_year', '')) if pub.get('bib', {}).get('pub_year') else ''
        venue = pub.get('bib', {}).get('venue', '') or pub.get('bib', {}).get('journal', '')
        volume = pub.get('bib', {}).get('volume', '')
        pages = pub.get('bib', {}).get('pages', '')
        doi = pub.get('pub_url', '')  # Google Scholar 可能没有直接的 DOI
        
        # 构建作者字符串
        author_list = []
        if isinstance(authors, list):
            for author in authors:
                if isinstance(author, str):
                    # 处理 "First Last" 格式，转换为 "Last, First"
                    parts = author.split()
                    if len(parts) >= 2:
                        family = parts[-1]
                        given = ' '.join(parts[:-1])
                        author_list.append(f"{family}, {given}")
                    else:
                        author_list.append(author)
        elif isinstance(authors, str):
            author_list = [authors]
        
        authors_str = ' and '.join(author_list) if author_list else ''
        
        # 确定条目类型
        entry_type = 'article'  # 默认为文章
        
        # 生成 BibTeX key
        if title:
            key = ''.join([w[0].upper() for w in title.split()[:3] if w])
            key = key.replace(' ', '').replace('.', '').replace(',', '')
        else:
            key = 'ref'
        
        # 构建 BibTeX 字符串
        bibtex_lines = [f"@{entry_type}{{{key},"]
        
        if authors_str:
            bibtex_lines.append(f"  author = {{{authors_str}}},")
        if title:
            bibtex_lines.append(f"  title = {{{title}}},")
        if venue:
            bibtex_lines.append(f"  journal = {{{venue}}},")
        if year:
            bibtex_lines.append(f"  year = {{{year}}},")
        if volume:
            bibtex_lines.append(f"  volume = {{{volume}}},")
        if pages:
            bibtex_lines.append(f"  pages = {{{pages}}},")
        if doi and 'doi.org' in doi:
            bibtex_lines.append(f"  doi = {{{doi}}},")
        
        # 移除最后一行的逗号
        if bibtex_lines:
            bibtex_lines[-1] = bibtex_lines[-1].rstrip(',')
        
        bibtex_lines.append("}")
        
        return '\n'.join(bibtex_lines)
        
    except Exception as e:
        print(f"转换 Google Scholar BibTeX 时出错：{e}")
        return None


if __name__ == '__main__':
    # 测试代码
    test_query = "Machine Learning in Healthcare"
    result = search_and_retrieve_bibtex(test_query)
    if result:
        print("检索成功：")
        print(result)
    else:
        print("检索失败")
