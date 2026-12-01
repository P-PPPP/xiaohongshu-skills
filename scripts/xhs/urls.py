"""小红书 URL 常量和构建函数。"""

from urllib.parse import urlencode

# 基础页面
EXPLORE_URL = "https://www.xiaohongshu.com/explore"
HOME_URL = "https://www.xiaohongshu.com"
PUBLISH_URL = "https://creator.xiaohongshu.com/publish/publish?source=official"


def make_feed_detail_url(feed_id: str, xsec_token: str) -> str:
    """构建 feed 详情页 URL。"""
    return (
        f"https://www.xiaohongshu.com/explore/{feed_id}?xsec_token={xsec_token}&xsec_source=pc_feed"
    )


def make_search_url(keyword: str) -> str:
    """构建搜索结果页 URL。"""
    params = urlencode({"keyword": keyword, "source": "web_explore_feed"})
    return f"https://www.xiaohongshu.com/search_result?{params}"


def make_user_profile_url(user_id: str, xsec_token: str) -> str:
    """构建用户主页 URL。"""
    return (
        f"https://www.xiaohongshu.com/user/profile/{user_id}"
        f"?xsec_token={xsec_token}&xsec_source=pc_note"
    )


def make_my_profile_tab_url(user_id: str, xsec_token: str, tab: str) -> str:
    """构建当前用户个人主页指定 Tab 的 URL。

    Args:
        user_id: 当前登录用户 ID。
        xsec_token: 用户主页 xsec_token。
        tab: "fav"（收藏）或 "liked"（点赞）。
    """
    params = [f"tab={tab}"]
    if tab == "fav":
        params.append("subTab=note")
    params.append(f"xsec_token={xsec_token}")
    params.append("xsec_source=pc_note")
    return f"https://www.xiaohongshu.com/user/profile/{user_id}?{'&'.join(params)}"
