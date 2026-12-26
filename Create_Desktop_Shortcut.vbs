Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

strDir = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = strDir & "\.venv\Scripts\pythonw.exe"
script = strDir & "\main.py"
ico = strDir & "\app\data\snaptranslate.ico"

Sub MakeShortcut(folderPath)
    Dim sc
    Set sc = WshShell.CreateShortcut(folderPath & "\SnapTranslate.lnk")
    sc.TargetPath = pythonw
    sc.Arguments = """" & script & """"
    sc.WorkingDirectory = strDir
    sc.Description = "SnapTranslate - Smooth Screen Region Translator"
    If fso.FileExists(ico) Then
        sc.IconLocation = ico & ", 0"
    End If
    sc.Save
End Sub

MakeShortcut WshShell.SpecialFolders("Desktop")
MakeShortcut WshShell.SpecialFolders("Programs")

If WScript.Arguments.Count = 0 Then
    MsgBox "Created SnapTranslate shortcuts on Desktop and Start Menu!" & vbCrLf & "You can also right-click the icon to Pin to Taskbar.", vbInformation, "SnapTranslate"
End If
