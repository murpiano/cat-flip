[Setup]
AppName=KeyFlip
AppVersion={#AppVersion}
AppPublisher=murpiano
AppPublisherURL=https://github.com/murpiano/key-flip
AppSupportURL=https://github.com/murpiano/key-flip/issues
DefaultDirName={autopf}\KeyFlip
DefaultGroupName=KeyFlip
OutputDir=dist
OutputBaseFilename=KeyFlip-Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\icon.ico
WizardImageFile=wizard_large.bmp
WizardSmallImageFile=wizard_small.bmp
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableProgramGroupPage=yes
DisableWelcomePage=no
AppMutex=KeyFlipSingleInstance

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"
Name: "startup"; Description: "Запускать KeyFlip вместе с Windows"; GroupDescription: "Параметры:"

[Files]
; Сборка onedir: рядом с exe лежит папка _internal с интерпретатором и данными.
Source: "dist\keyFlip\*"; DestDir: "{app}"; \
  Flags: ignoreversion recursesubdirs createallsubdirs
Source: "icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\KeyFlip"; Filename: "{app}\keyFlip.exe"; IconFilename: "{app}\icon.ico"
Name: "{group}\Удалить KeyFlip"; Filename: "{uninstallexe}"
Name: "{commondesktop}\KeyFlip"; Filename: "{app}\keyFlip.exe"; IconFilename: "{app}\icon.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\Run"; \
  ValueType: string; ValueName: "KeyFlip"; \
  ValueData: """{app}\keyFlip.exe"""; \
  Flags: uninsdeletevalue; Tasks: startup
; Автозапуск прежнего имени поднимал бы вторую, старую копию параллельно.
Root: HKCU; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\Run"; \
  ValueType: none; ValueName: "CatFlip"; Flags: deletevalue

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c taskkill /f /im keyFlip.exe"; Flags: runhidden

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: dirifempty; Name: "{app}"

[Run]
; runasoriginaluser: при установке с повышением без этого флага приложение
; наследует права администратора — тогда настройки и автозапуск уходят в
; профиль админа, а глобальный хоткей не доходит до обычных приложений.
Filename: "{app}\keyFlip.exe"; \
  Description: "Запустить KeyFlip"; \
  Flags: nowait postinstall skipifsilent runasoriginaluser

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  { Обновление поверх работающей копии: файл занят, а запущенная из [Run]
    новая копия конфликтовала бы с живой старой. }
  Exec(ExpandConstant('{cmd}'), '/c taskkill /f /im keyFlip.exe', '',
       SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{cmd}'), '/c taskkill /f /im catFlip.exe', '',
       SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
