Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
strDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = strDir & "\.venv\Scripts\pythonw.exe"
script = strDir & "\main.py"
WshShell.CurrentDirectory = strDir
WshShell.Run """" & pythonw & """ """ & script & """", 0, False
