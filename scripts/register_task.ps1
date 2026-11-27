$action  = New-ScheduledTaskAction -Execute (Join-Path $PSScriptRoot "daily_close.bat")
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 15:10
$set     = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "stock_daily_close" -Action $action -Trigger $trigger -Settings $set -Description "a-share-watch-assistant: sync fills + review + close signals" -Force | Out-Null
Get-ScheduledTask -TaskName "stock_daily_close" | Select-Object TaskName,State | Format-List
(Get-ScheduledTaskInfo -TaskName "stock_daily_close").NextRunTime
