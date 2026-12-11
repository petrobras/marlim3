; Windows installer for the Marlim 3 desktop interface (Inno Setup 6), from the PyInstaller folder
; dist\Marlim3-UI (see marlim3-ui.spec). Built by .github/workflows/ui-installer.yml:
;
;   iscc /DAppVersion=26.1.0 /DSourceDir=..\dist\Marlim3-UI packaging\marlim3-ui.iss   (from tools\marlim3_ui)
;
; With /DSign (and an iscc /Ssigntool=... command) the uninstaller is signed as well; the executable is
; signed before this runs and the installer after.
;
; Per-user install by default (no administrator needed; the dialog offers all users). The .mr3
; association, the Start-menu entry and the uninstaller come from here; the in-app association offer
; stays for portable copies.

#ifndef AppVersion
  #error Pass /DAppVersion=<version from tools/marlim3_ui/pyproject.toml>
#endif
#ifndef SourceDir
  #define SourceDir "..\..\..\dist\Marlim3-UI"
#endif

[Setup]
AppId={{6F0B8C1E-4A4D-4C64-9D59-3F6A0E2B7C31}
AppName=Marlim 3
AppVersion={#AppVersion}
AppVerName=Marlim 3 {#AppVersion}
AppPublisher=Marlim 3
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\Marlim 3
DefaultGroupName=Marlim 3
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes
OutputDir=..\..\..\dist
OutputBaseFilename=Marlim3-UI-{#AppVersion}-setup
SetupIconFile=..\..\marlim3_desktop\assets\icons\app-icon.ico
UninstallDisplayIcon={app}\Marlim3-UI.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
#ifdef Sign
SignTool=signtool
SignedUninstaller=yes
#endif

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "association"; Description: "{cm:AssocFileExtension,Marlim 3,.mr3}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Marlim 3"; Filename: "{app}\Marlim3-UI.exe"
Name: "{autodesktop}\Marlim 3"; Filename: "{app}\Marlim3-UI.exe"; Tasks: desktopicon

[Registry]
; HKA is HKCU for a per-user install and HKLM for all users; removed again by the uninstaller.
Root: HKA; Subkey: "Software\Classes\.mr3"; ValueType: string; ValueName: ""; ValueData: "Marlim3.Model"; Flags: uninsdeletevalue; Tasks: association
Root: HKA; Subkey: "Software\Classes\Marlim3.Model"; ValueType: string; ValueName: ""; ValueData: "Marlim 3 model"; Flags: uninsdeletekey; Tasks: association
Root: HKA; Subkey: "Software\Classes\Marlim3.Model\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\Marlim3-UI.exe,0"; Tasks: association
Root: HKA; Subkey: "Software\Classes\Marlim3.Model\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Marlim3-UI.exe"" ""%1"""; Tasks: association

[Run]
Filename: "{app}\Marlim3-UI.exe"; Description: "{cm:LaunchProgram,Marlim 3}"; Flags: nowait postinstall skipifsilent
