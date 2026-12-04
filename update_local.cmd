@echo off
rem Local job: fetch foreign-company (Workday) jobs and push. Cloud IPs get HTTP 429 there.
cd /d D:\Claude-project\shanghai-job-radar
set PYTHONIOENCODING=utf-8
git pull -q --rebase origin main >> local_update.log 2>&1
python scraper\radar.py --only wd >> local_update.log 2>&1
git add data\jobs.json data\status.json
git diff --cached --quiet && goto :eof
git commit -q -m "data: local workday update" >> local_update.log 2>&1
git push -q origin main >> local_update.log 2>&1
