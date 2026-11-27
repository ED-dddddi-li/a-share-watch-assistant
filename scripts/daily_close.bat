@echo off
rem Run after market close: sync fills + trade review + close signals. Called by scheduled task stock_daily_close.
cd /d "%~dp0.."
if not exist logs mkdir logs
set LOG=logs\daily_close.log
echo ===== %date% %time% ===== >> "%LOG%"
rem Sync today's fills from the trading client into Obsidian (waits until the PC is idle, query page only).
.venv\Scripts\python.exe -X utf8 -W ignore quant\broker_sync.py >> "%LOG%" 2>&1
.venv\Scripts\python.exe -X utf8 review\review.py >> "%LOG%" 2>&1
rem Close signals last: a popup waits for OK when there is a signal.
.venv\Scripts\python.exe -X utf8 quant\monitor.py --close >> "%LOG%" 2>&1
