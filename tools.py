import requests
from bs4 import BeautifulSoup
from gnews import GNews
from ddgs import DDGS
from langchain_core.tools import tool
from datetime import datetime
import twstock

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8",
}


def _company_name(stock_code: str) -> str:
    """查詢台股代碼對應的中文公司名，查無資料時回傳 None。"""
    info = twstock.codes.get(stock_code)
    return info.name if info else None


def _parse_gnews_date(date_str: str) -> datetime:
    try:
        return datetime.strptime(date_str, "%a, %d %b %Y %H:%M:%S %Z")
    except Exception:
        return datetime.min


def _resolve_url(title: str, publisher_href: str) -> str | None:
    """
    用 DDGS text 在發布商網站搜尋文章標題，取得真實文章 URL。
    """
    domain = publisher_href.replace("https://", "").replace("http://", "").rstrip("/")
    if not domain:
        return None
    query = f"site:{domain} {title[:40]}"
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=1))
            if results:
                return results[0].get("href")
    except Exception:
        pass
    return None


def _fetch_article_text(url: str, max_chars: int = 3000) -> str:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10, allow_redirects=True)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "figure"]):
            tag.decompose()
        paragraphs = soup.find_all("p")
        text = " ".join(
            p.get_text(strip=True)
            for p in paragraphs
            if len(p.get_text(strip=True)) > 30
        )
        if text:
            return text[:max_chars]
        return soup.get_text(separator=" ", strip=True)[:max_chars]
    except Exception as e:
        return f"[無法讀取文章內容: {e}]"


@tool
def search_stock_news(stock_code: str) -> list[dict]:
    """
    根據台股代碼，從 Google News 取得最新 10 篇相關新聞，
    回傳包含標題、日期、連結和文章內容的清單。
    """
    company = _company_name(stock_code)
    if not company:
        return []  # 代碼不存在，讓 agent 層回報錯誤

    # Step 1: gnews 取最近 20 篇，排序後取最新 10 篇
    gn = GNews(language="zh-TW", country="TW", max_results=20, period="7d")
    raw = gn.get_news(company)
    raw.sort(key=lambda a: _parse_gnews_date(a.get("published date", "")), reverse=True)

    results = []
    seen_urls: set[str] = set()

    for item in raw:
        if len(results) >= 10:
            break

        raw_title = item.get("title", "").strip()
        # 去掉標題尾端的 " - 來源名" 後綴
        clean_title = raw_title.rsplit(" - ", 1)[0].strip() if " - " in raw_title else raw_title
        date = item.get("published date", "")
        publisher_href = item.get("publisher", {}).get("href", "")

        # Step 2: 透過 DDGS site-search 取得真實文章 URL
        real_url = _resolve_url(clean_title, publisher_href)
        if not real_url or real_url in seen_urls:
            continue
        seen_urls.add(real_url)

        # Step 3: BeautifulSoup 爬取完整文章
        content = _fetch_article_text(real_url)

        results.append({
            "title": clean_title,
            "url": real_url,
            "date": date,
            "content": content,
        })

    return results
