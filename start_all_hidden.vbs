' Hidden launcher for start_all.sh, invoked by Task Scheduler.
' wscript is a GUI-subsystem binary (no console flash); it then runs bash with
' a hidden window (0) and waits for it to exit (True) so the scheduled task's
' running time reflects the script, keeping IgnoreNew overlap protection valid.
Dim bash, scriptPath
bash = "C:\Users\KZHANG82\AppData\Local\Programs\Git\usr\bin\bash.exe"
scriptPath = "/c/Kais_Projects/Git_Projects/Github/starMindAgent/start_all.sh"
CreateObject("WScript.Shell").Run """" & bash & """ -lc " & scriptPath, 0, True
