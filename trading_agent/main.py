#!/usr/bin/env python3
"""Trading Agent 统一入口"""
import sys

USAGE = """\
Trading Agent — A 股监控 & 模拟交易系统

用法:
  python main.py <command>

可用命令:
  run           启动自动调度（全自动，推荐）
  screen        仅更新股票池（screener）
  monitor       仅启动盘中监控（含模拟交易）
  stats         查看模拟交易统计
  test-notify   测试微信推送
  help          显示本帮助信息
"""


def cmd_run():
    from scheduler import run_scheduler
    run_scheduler()


def cmd_screen():
    from screener import update_watchlist
    update_watchlist()


def cmd_monitor():
    from monitor import run_monitor
    run_monitor()


def cmd_stats():
    from paper_trading import print_stats
    print_stats()


def cmd_test_notify():
    from notifier import send_wechat
    ok = send_wechat("Trading Agent 测试", "如果你收到这条消息，说明推送配置正常！")
    print("推送结果：", "成功" if ok else "失败")


COMMANDS = {
    "run": cmd_run,
    "screen": cmd_screen,
    "monitor": cmd_monitor,
    "stats": cmd_stats,
    "test-notify": cmd_test_notify,
    "help": lambda: print(USAGE),
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(USAGE)
        sys.exit(0 if len(sys.argv) < 2 or sys.argv[1] == "help" else 1)

    COMMANDS[sys.argv[1]]()


if __name__ == "__main__":
    main()
