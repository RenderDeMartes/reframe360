; The installer. build.ps1 passes Version and Source (the folder PyInstaller made).
#ifndef Version
  #define Version "1.0.0"
#endif
#ifndef Source
  #define Source "..\dist\360 Reframe"
#endif

[Setup]
AppId={{6CD40E0F-9125-466E-818A-6230691FAEC3}
AppName=360 Reframe
AppVersion={#Version}
AppVerName=360 Reframe {#Version}
AppPublisher=Render de Martes
AppPublisherURL=https://github.com/RenderDeMartes/reframe360
VersionInfoVersion={#Version}
DefaultDirName={autopf}\360 Reframe
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
SetupIconFile=..\reframe360\web\icon.ico
UninstallDisplayIcon={app}\360 Reframe.exe
UninstallDisplayName=360 Reframe
WizardStyle=modern
OutputDir=..\dist
OutputBaseFilename=360-Reframe-{#Version}-setup
Compression=lzma2/max
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
SolidCompression=yes
AppMutex=360Reframe
CloseApplications=force
RestartApplications=no
ChangesAssociations=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[CustomMessages]
en.Menu=Add "Edit with 360 Reframe" to the right-click menu of .insv and .insp files
es.Menu=Añadir "Editar con 360 Reframe" al menú contextual de los archivos .insv y .insp
en.Edit=Edit with 360 Reframe
es.Edit=Editar con 360 Reframe

[Tasks]
Name: "desktop"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "menu"; Description: "{cm:Menu}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\360 Reframe"; Filename: "{app}\360 Reframe.exe"; AppUserModelID: "RenderDeMartes.360Reframe"
Name: "{autodesktop}\360 Reframe"; Filename: "{app}\360 Reframe.exe"; AppUserModelID: "RenderDeMartes.360Reframe"; Tasks: desktop

[Registry]
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insv\shell\360Reframe"; ValueType: string; ValueData: "{cm:Edit}"; Flags: uninsdeletekey; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insv\shell\360Reframe"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\360 Reframe.exe"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insv\shell\360Reframe\command"; ValueType: string; ValueData: """{app}\360 Reframe.exe"" ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insp\shell\360Reframe"; ValueType: string; ValueData: "{cm:Edit}"; Flags: uninsdeletekey; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insp\shell\360Reframe"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\360 Reframe.exe"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insp\shell\360Reframe\command"; ValueType: string; ValueData: """{app}\360 Reframe.exe"" ""%1"""; Tasks: menu

[Run]
Filename: "{app}\360 Reframe.exe"; Description: "{cm:LaunchProgram,360 Reframe}"; Flags: nowait postinstall skipifsilent
