Unicode true
!include "MUI2.nsh"

Name "净图匣"
OutFile "${INSTALLER_OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\ScreenshotPrivacyCleaner"
InstallDirRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ICON "${APP_ICON}"
!define MUI_UNICON "${APP_ICON}"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Section
    SetShellVarContext current
    SetOutPath "$INSTDIR"
    File /oname=ScreenshotPrivacyCleaner.exe "${APP_EXE}"
    File /oname=LICENSE.txt "${APP_LICENSE}"
    File /oname=THIRD-PARTY-NOTICES.md "${APP_NOTICES}"
    SetOutPath "$INSTDIR\licenses"
    File /oname=CPython.txt "${PYTHON_LICENSE}"
    File /oname=Pillow.txt "${PILLOW_LICENSE}"
    File /oname=Tcl-Tk.txt "${TK_LICENSE}"
    SetOutPath "$INSTDIR"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    CreateDirectory "$SMPROGRAMS\净图匣"
    CreateShortCut "$SMPROGRAMS\净图匣\净图匣.lnk" "$INSTDIR\ScreenshotPrivacyCleaner.exe"
    IfFileExists "$SMPROGRAMS\净图匣\净图匣.lnk" 0 +3
    Delete "$SMPROGRAMS\截图隐私清理\截图隐私清理.lnk"
    RMDir "$SMPROGRAMS\截图隐私清理"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "DisplayName" "净图匣"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "DisplayVersion" "${APP_VERSION}"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "DisplayIcon" "$INSTDIR\ScreenshotPrivacyCleaner.exe"
    WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "NoModify" 1
    WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner" "NoRepair" 1
SectionEnd

Section "Uninstall"
    SetShellVarContext current
    Delete "$SMPROGRAMS\净图匣\净图匣.lnk"
    RMDir "$SMPROGRAMS\净图匣"
    Delete "$INSTDIR\ScreenshotPrivacyCleaner.exe"
    Delete "$INSTDIR\LICENSE.txt"
    Delete "$INSTDIR\THIRD-PARTY-NOTICES.md"
    Delete "$INSTDIR\licenses\CPython.txt"
    Delete "$INSTDIR\licenses\Pillow.txt"
    Delete "$INSTDIR\licenses\Tcl-Tk.txt"
    RMDir "$INSTDIR\licenses"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ScreenshotPrivacyCleaner"
SectionEnd
