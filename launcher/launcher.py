"""盯盘联动.exe 的源码：用项目自己的 .venv 运行 quant/link.py（盯盘 + 飞书 + Obsidian）。

exe 只是启动器，改配置或代码不用重新打包。只能开一个，防止两个进程同时收飞书指令把买卖记两次。
打包（在项目根目录）：uvx --python 3.12 pyinstaller --onefile --name 盯盘联动 --distpath . launcher/launcher.py
exe 要放在项目根目录（和 quant/、.venv/ 同级）。
"""
import ctypes
import os
import subprocess
import sys

# 打包后按 exe 所在目录找项目；直接用 python 运行时按本文件的上一级目录
if getattr(sys, "frozen", False):
    ROOT = os.path.dirname(sys.executable)
else:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")


def pause(msg: str) -> None:
    print(msg)
    input("按回车关闭窗口...")


def main() -> int:
    os.system("title 盯盘联动（关闭窗口即退出）")
    ctypes.windll.kernel32.CreateMutexW(None, False, r"Global\a_share_watch_assistant_single_instance")
    if ctypes.windll.kernel32.GetLastError() == 183:          # ERROR_ALREADY_EXISTS
        pause("盯盘联动已经在运行了（看任务栏里另一个窗口），不用再开。")
        return 1
    if not os.path.exists(PY):
        pause(f"找不到 {PY}。请把 exe 放在项目根目录，并按 README 先建好 .venv。")
        return 1
    try:
        code = subprocess.call([PY, "-X", "utf8", os.path.join("quant", "link.py")], cwd=ROOT)
    except KeyboardInterrupt:
        code = 0
    if code:
        pause(f"程序异常退出（代码 {code}），上面是出错信息。")
    return code


if __name__ == "__main__":
    sys.exit(main())
