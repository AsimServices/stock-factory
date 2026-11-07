@echo off
rem One-click: upload every image in inbox\ to the Supabase staging bucket and
rem move them to inbox\uploaded\. The cloud worker takes it from there; videos
rem land in Google Drive under Videos\<date>\. Optional account argument:
rem   upload.bat Account_2
cd /d "%~dp0"
if "%~1"=="" (
  uv run --no-project --python 3.12 --with requests --with python-dotenv python upload.py
) else (
  uv run --no-project --python 3.12 --with requests --with python-dotenv python upload.py --account %1
)
pause
