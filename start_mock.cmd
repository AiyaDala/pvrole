@echo off
rem 本地演示模式：不调用云端模型，演示 校验->检索->Prompt 链路
cd /d "%~dp0"
set AI_PROVIDER=mock
python app.py
pause