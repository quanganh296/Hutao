Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
pywPath = baseDir & "\desktop_app\.venv\Scripts\pythonw.exe"
mainPath = baseDir & "\desktop_app\main.py"

If fso.FileExists(pywPath) Then
    shell.CurrentDirectory = baseDir & "\desktop_app"
    shell.Run """" & pywPath & """ """ & mainPath & """", 0, False
Else
    batPath = baseDir & "\HutaoDot.bat"
    shell.Run """" & batPath & """", 1, False
End If
