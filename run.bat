@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 桌面精灵
echo 🧠 桌面精灵正在启动...
echo.
echo 提示：精灵将出现在右下角，控制台将自动弹出
echo.
python main.py
if %errorlevel% neq 0 (
    echo.
    echo ❌ 启动失败，请检查 Python 是否已安装
    echo 尝试运行: pip install -r requirements.txt
    pause
)
