@echo off
rem Checks EDGAR for new Form 4 filings and sends Discord alerts. Schedule it with
rem Windows Task Scheduler (see README).
cd /d "%~dp0"
venv\Scripts\python radar.py poll >> data\poll.log 2>&1
