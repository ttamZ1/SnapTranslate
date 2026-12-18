Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
strDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = strDir & "\.venv\Scripts\pythonw.exe"
script = strDir & "\main.py"
extraArgs = ""
For Each a In WScript.Arguments
  extraArgs = extraArgs & " " & a
Next
WshShell.CurrentDirectory = strDir
WshShell.Run """" & pythonw & """ """ & script & """" & extraArgs, 0, False
