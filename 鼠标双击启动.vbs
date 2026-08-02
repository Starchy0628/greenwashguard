' ============================================================
' 谛观 GreenwashGuard — 一键静默启动脚本
' 双击此文件即可静默启动系统（无黑框），自动打开浏览器
' ============================================================
Option Explicit
Dim objShell, objFSO, strRoot, strPython, strLauncher
Set objShell = CreateObject("WScript.Shell")
Set objFSO = CreateObject("Scripting.FileSystemObject")

strRoot = objFSO.GetParentFolderName(WScript.ScriptFullName)
strLauncher = strRoot & "\系统启动运行.py"

' 优先使用 pythonw.exe（无控制台窗口），其次使用 py launcher
If objFSO.FileExists("pythonw.exe") Then
    strPython = "pythonw.exe"
ElseIf objFSO.FileExists("py.exe") Then
    strPython = "py.exe"
Else
    ' 兜底：使用 python.exe
    strPython = "python.exe"
End If

' 后台静默执行启动器（不显示任何窗口）
objShell.Run strPython & " """ & strLauncher & """", 0, False

Set objShell = Nothing
Set objFSO = Nothing
