[Setup]
AppId={{8E3C6B42-7A1E-4C2B-9D81-5F2B8A10E401}
AppName=VideoKing
AppVersion=0.1.0
AppPublisher=Blueking (BlueKing Studios)
DefaultDirName={autopf}\VideoKing
DefaultGroupName=VideoKing
AllowNoIcons=yes
OutputDir=..\dist
OutputBaseFilename=VideoKingSetup
SetupIconFile=..\assets\video_king.ico
UninstallDisplayIcon={app}\VideoKing.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
DisableDirPage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\VideoKing\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\VideoKing"; Filename: "{app}\VideoKing.exe"; IconFilename: "{app}\VideoKing.exe"
Name: "{group}\Uninstall VideoKing"; Filename: "{uninstallexe}"
Name: "{autodesktop}\VideoKing"; Filename: "{app}\VideoKing.exe"; IconFilename: "{app}\VideoKing.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\VideoKing.exe"; Description: "{cm:LaunchProgram,VideoKing}"; Flags: nowait postinstall skipifsilent

[Code]
function IsAlreadyInstalled(): Boolean;
var
  Key: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E3C6B42-7A1E-4C2B-9D81-5F2B8A10E401}_is1';
  Result := RegKeyExists(HKCU, Key) or RegKeyExists(HKLM, Key);
end;

procedure InitializeWizard();
begin
  if IsAlreadyInstalled() then
  begin
    WizardForm.WelcomeLabel1.Caption := 'Update VideoKing';
    WizardForm.WelcomeLabel2.Caption :=
      'VideoKing is already installed on your computer.' + #13#10 + #13#10 +
      'Setup will update your existing installation to VideoKing {#SetupSetting("AppVersion")} (keeping your settings and playlists), or you can pick a different folder on the next step.' + #13#10 + #13#10 +
      'Click Next to continue, or Cancel to exit Setup.';
  end;
end;
