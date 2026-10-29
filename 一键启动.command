#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
demo_python="$(command -v python3)"
if [[ -z "$demo_python" ]]; then
  print "未找到 Python 3，请先安装 Python 3.10 或更新版本。"
  exit 1
fi
if ! "$demo_python" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  print "需要 Python 3.10 或更新版本，请升级后重试。"
  read "?按回车关闭窗口。"
  exit 1
fi
"$demo_python" launcher.py start
if [[ $? -ne 0 ]]; then
  read "?按回车关闭窗口。"
fi
