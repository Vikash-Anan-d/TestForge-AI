@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Run Start.cmd first, then close the server. & pause & exit /b 1)
.venv\Scripts\python.exe -m ensurepip
.venv\Scripts\python.exe -m pip install diskcache jinja2 || goto fail
.venv\Scripts\python.exe -m pip install --no-deps --only-binary=:all: --index-url https://abetlen.github.io/llama-cpp-python/whl/cpu llama-cpp-python==0.3.19 || goto fail
if exist qwen.gguf goto verify
curl.exe -fL --retry 2 -o qwen.partial "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_0.gguf" || goto fail
.venv\Scripts\python.exe -c "import hashlib,pathlib; p=pathlib.Path('qwen.partial'); assert hashlib.sha256(p.read_bytes()).hexdigest()=='7671c0c304e6ce5a7fc577bcb12aba01e2c155cc2efd29b2213c95b18edaf6ed'; p.rename('qwen.gguf')" || goto fail
:verify
.venv\Scripts\python.exe -c "from local_ai import generate;print(generate('Verify h1 is visible'))" || goto fail
echo Ready.
pause
exit /b
:fail
echo Please check the error above.
pause
