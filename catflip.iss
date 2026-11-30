[Setup]
AppName=CatFlip
AppVersion={#AppVersion}
AppPublisher=murpiano
AppPublisherURL=https://github.com/murpiano/cat-flip
AppSupportURL=https://github.com/murpiano/cat-flip/issues
DefaultDirName={autopf}\CatFlip
DefaultGroupName=CatFlip
OutputDir=dist
OutputBaseFilename=CatFlip-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\catFlip.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableProgramGroupPage=yes
DisableWelcomePage=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"
Name: "startup"; Description: "Запускать CatFlip вместе с Windows"; GroupDescription: "Параметры:"

[Files]
Source: "dist\catFlip.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\CatFlip"; Filename: "{app}\catFlip.exe"
Name: "{group}\Удалить CatFlip"; Filename: "{uninstallexe}"
Name: "{commondesktop}\CatFlip"; Filename: "{app}\catFlip.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\Run"; \
  ValueType: string; ValueName: "CatFlip"; \
  ValueData: """{app}\catFlip.exe"""; \
  Flags: uninsdeletevalue; Tasks: startup

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c taskkill /f /im catFlip.exe"; Flags: runhidden

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Run]
Filename: "{app}\catFlip.exe"; \
  Description: "Запустить CatFlip"; \
  Flags: nowait postinstall skipifsilent
