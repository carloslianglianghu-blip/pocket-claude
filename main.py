#!/usr/bin/env python3
"""
Claude Code Bridge - 多平台消息入口

支持: Telegram, 钉钉
用法: python main.py [--platform telegram|dingtalk]
"""
import os
import sys
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    parser = argparse.ArgumentParser(description="Claude Code Bridge")
    parser.add_argument(
        "--platform",
        choices=["telegram", "dingtalk"],
        default="dingtalk",
        help="选择平台 (telegram 或 dingtalk)"
    )
    args = parser.parse_args()

    if args.platform == "telegram":
        from bot.handlers import main as telegram_main
        telegram_main()
    elif args.platform == "dingtalk":
        import asyncio
        from dingtalk.main import main as dingtalk_main
        asyncio.run(dingtalk_main())


if __name__ == "__main__":
    main()