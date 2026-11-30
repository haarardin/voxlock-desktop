#ifndef AppVersion
  #define AppVersion "0.0.1"
#endif
#ifndef BundleDir
  #error "Pass /DBundleDir=<absolute path to dist\VoxLockDesktop>"
#endif
#ifndef IconPath
  #error "Pass /DIconPath=<absolute path to icon>"
#endif

[Setup]
AppId={{2AC48D4F-5FC2-4317-9E9B-9CDAEAAB19D4}
AppName=VoxLock Desktop
AppVersion={#AppVersion}
AppPublisher=VoxLock Desktop contributors
AppPublisherURL=https://github.com/haarardin/voxlock-desktop
AppSupportURL=https://github.com/haarardin/voxlock-desktop/issues
DefaultDirName={localappdata}\Programs\VoxLock Desktop
DefaultGroupName=VoxLock Desktop
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\VoxLockDesktop.exe
SetupIconFile={#IconPath}
OutputDir=..\..\release
OutputBaseFilename=VoxLockDesktop-{#AppVersion}-windows-x64-setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\VoxLock Desktop"; Filename: "{app}\VoxLockDesktop.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\VoxLock Desktop"; Filename: "{app}\VoxLockDesktop.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\VoxLockDesktop.exe"; Description: "Start VoxLock Desktop"; Flags: nowait postinstall skipifsilent
