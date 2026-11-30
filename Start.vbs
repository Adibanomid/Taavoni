Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
base = fs.GetParentFolderName(WScript.ScriptFullName)
python = fs.BuildPath(base, ".venv\Scripts\pythonw.exe")
If Not fs.FileExists(python) Then
    python = fs.BuildPath(fs.GetParentFolderName(base), "env\Scripts\pythonw.exe")
End If
If Not fs.FileExists(python) Then
    MsgBox "Python environment missing. Follow README setup first."
    WScript.Quit 1
End If
shell.Run Chr(34) & python & Chr(34) & " " & Chr(34) & fs.BuildPath(base, "local_launcher.py") & Chr(34) & " start", 0, False
