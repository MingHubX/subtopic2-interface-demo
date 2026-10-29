#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
demo_python="$(command -v python3)"
if [[ -z "$demo_python" ]]; then
  print "未找到 Python 3。"
  exit 1
fi
"$demo_python" launcher.py stop
