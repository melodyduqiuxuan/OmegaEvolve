"""微信推送模块 - 使用 Server酱"""
import logging
import requests
from datetime import datetime

from .config import SCKEY

log = logging.getLogger(__name__)


def send_wechat(title: str, content: str = "") -> bool:
    """
    发送微信通知

    Args:
        title: 消息标题（必填，最长 256 字符）
        content: 消息内容（选填，支持 Markdown）

    Returns:
        是否发送成功
    """
    if not SCKEY:
        log.error("SCKEY 未配置")
        return False

    url = f"https://sctapi.ftqq.com/{SCKEY}.send"
    data = {"title": title, "desp": content}

    try:
        resp = requests.post(url, data=data, timeout=10)
        result = resp.json()
        if result.get("code") == 0:
            log.info("推送成功：%s", title)
            return True
        else:
            log.warning("推送失败：%s", result.get("message"))
            return False
    except Exception as e:
        log.error("请求异常：%s", e)
        return False


def notify_signal(stock_code: str, stock_name: str, signal_type: str, price: float):
    """推送交易信号通知"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    title = f"【{signal_type}】{stock_name}({stock_code})"
    content = (
        f"## 信号详情\n\n"
        f"- **股票代码**：{stock_code}\n"
        f"- **股票名称**：{stock_name}\n"
        f"- **信号类型**：{signal_type}\n"
        f"- **当前价格**：{price:.2f}\n"
        f"- **触发时间**：{now}\n"
    )
    return send_wechat(title, content)
