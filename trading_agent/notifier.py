"""微信推送模块 - 使用 Server酱"""
import requests
from datetime import datetime
from config import SCKEY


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
        print("[notifier] 错误：SCKEY 未配置")
        return False
    
    url = f"https://sctapi.ftqq.com/{SCKEY}.send"
    data = {"title": title, "desp": content}
    
    try:
        resp = requests.post(url, data=data, timeout=10)
        result = resp.json()
        if result.get("code") == 0:
            print(f"[notifier] 推送成功：{title}")
            return True
        else:
            print(f"[notifier] 推送失败：{result.get('message')}")
            return False
    except Exception as e:
        print(f"[notifier] 请求异常：{e}")
        return False


def notify_signal(stock_code: str, stock_name: str, signal_type: str, price: float):
    """
    推送交易信号通知
    
    Args:
        stock_code: 股票代码
        stock_name: 股票名称
        signal_type: 信号类型
        price: 当前价格
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    title = f"【{signal_type}】{stock_name}({stock_code})"
    content = f"""
## 信号详情

- **股票代码**：{stock_code}
- **股票名称**：{stock_name}
- **信号类型**：{signal_type}
- **当前价格**：{price:.2f}
- **触发时间**：{now}
"""
    return send_wechat(title, content)


if __name__ == "__main__":
    success = send_wechat("Trading Agent 测试", "如果你收到这条消息，说明推送配置正常！")
    print("测试结果：", "成功" if success else "失败")
