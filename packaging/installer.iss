; The installer, for Inno Setup 6.7 or newer. build.ps1 passes Name, Version and Source (the folder PyInstaller made).
#ifndef Name
  #define Name "360 Reframer"
#endif
#ifndef Version
  #define Version "1.0.0"
#endif
#ifndef Source
  #define Source "..\dist\" + Name
#endif

[Setup]
AppId={{6CD40E0F-9125-466E-818A-6230691FAEC3}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher=Render de Martes
AppPublisherURL=https://github.com/RenderDeMartes/reframe360
VersionInfoVersion={#Version}
DefaultDirName={autopf}\{#Name}
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
SetupIconFile=..\reframe360\web\icon.ico
UninstallDisplayIcon={app}\{#Name}.exe
UninstallDisplayName={#Name}
WizardStyle=modern dark includetitlebar
WizardBackColor=#141518
WizardImageFile=wizard.png
WizardImageBackColor=#0E0F12
WizardSmallImageFile=wizard-small.png
WizardSmallImageBackColor=#141518
OutputDir=..\dist
OutputBaseFilename=360-Reframer-{#Version}-setup
Compression=lzma2/max
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
SolidCompression=yes
AppMutex=360Reframer,360Reframe
CloseApplications=force
RestartApplications=no
ChangesAssociations=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Messages]
en.WelcomeLabel1=Film everything.%nPoint the camera later.
en.WelcomeLabel2=This installs [name/ver] on your computer.%n%nYour clips and your edits are not touched.
es.WelcomeLabel1=Grábalo todo.%nApunta la cámara después.
es.WelcomeLabel2=Esto instala [name/ver] en este equipo.%n%nSus clips y sus ediciones no se tocan.

[CustomMessages]
en.Menu=Add "Edit with {#Name}" to the right-click menu of .insv and .insp files
es.Menu=Añadir "Editar con {#Name}" al menú contextual de los archivos .insv y .insp
en.Edit=Edit with {#Name}
es.Edit=Editar con {#Name}

[Tasks]
Name: "desktop"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "menu"; Description: "{cm:Menu}"

; What the app was called before
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\360 Reframe.exe"
Type: files; Name: "{autoprograms}\360 Reframe.lnk"
Type: files; Name: "{autodesktop}\360 Reframe.lnk"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"; AppUserModelID: "RenderDeMartes.360Reframer"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Name}.exe"; AppUserModelID: "RenderDeMartes.360Reframer"; Tasks: desktop

[Registry]
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insv\shell\360Reframe"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insp\shell\360Reframe"; ValueType: none; Flags: deletekey
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insv\shell\360Reframer"; ValueType: string; ValueData: "{cm:Edit}"; Flags: uninsdeletekey; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insv\shell\360Reframer"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#Name}.exe"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insv\shell\360Reframer\command"; ValueType: string; ValueData: """{app}\{#Name}.exe"" ""%1"""; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insp\shell\360Reframer"; ValueType: string; ValueData: "{cm:Edit}"; Flags: uninsdeletekey; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insp\shell\360Reframer"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#Name}.exe"; Tasks: menu
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.insp\shell\360Reframer\command"; ValueType: string; ValueData: """{app}\{#Name}.exe"" ""%1"""; Tasks: menu

[Run]
Filename: "{app}\{#Name}.exe"; Description: "{cm:LaunchProgram,{#Name}}"; Flags: nowait postinstall skipifsilent
