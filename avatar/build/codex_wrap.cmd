@echo off
rem Point CODEX_EXE at this file. CODEX_WRAP_PYTHON is the Python that runs the wrapper (default: python from PATH).
if not defined CODEX_WRAP_PYTHON set CODEX_WRAP_PYTHON=python
"%CODEX_WRAP_PYTHON%" -I "%~dp0codex_wrap.py" %*
