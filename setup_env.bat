@echo off
REM 激活conda环境并安装依赖的批处理脚本

echo 正在激活conda环境 reference_processor...
call conda activate reference_processor

echo.
echo 当前Python版本:
python --version

echo.
echo 当前pip版本:
pip --version

echo.
echo 正在安装项目依赖...
pip install -r requirements.txt

echo.
echo 环境设置完成！
echo 您现在可以使用以下命令运行程序:
echo   python main.py
pause

