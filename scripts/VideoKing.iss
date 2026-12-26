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
DisableWelcomePage=no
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
function GetInstalledVersion(var Ver: String): Boolean;
var
  Key: String;
begin
  Key := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{8E3C6B42-7A1E-4C2B-9D81-5F2B8A10E401}_is1';
  Result := RegQueryStringValue(HKCU, Key, 'DisplayVersion', Ver);
  if not Result then
    Result := RegQueryStringValue(HKLM, Key, 'DisplayVersion', Ver);
end;

procedure InitializeWizard();
var
  InstalledVer: String;
  NewVer: String;
  VNew, VOld: Int64;
begin
  NewVer := '{#SetupSetting("AppVersion")}';
  if GetInstalledVersion(InstalledVer) then
  begin
    if StrToVersion(NewVer, VNew) and StrToVersion(InstalledVer, VOld) then
    begin
      if ComparePackedVersion(VNew, VOld) > 0 then
      begin
        WizardForm.WelcomeLabel1.Caption := 'Update VideoKing (' + InstalledVer + ' -> ' + NewVer + ')';
        WizardForm.WelcomeLabel2.Caption :=
          'VideoKing ' + InstalledVer + ' is already installed on your computer.' + #13#10 + #13#10 +
          'Continuing will update your existing installation to the newer VideoKing ' + NewVer +
          ' (your settings and playlists will be kept).' + #13#10 + #13#10 +
          'Click Next to choose or confirm your folder, or Cancel to exit Setup.';
      end
      else if ComparePackedVersion(VNew, VOld) < 0 then
      begin
        WizardForm.WelcomeLabel1.Caption := 'Downgrade Warning (' + InstalledVer + ' -> ' + NewVer + ')';
        WizardForm.WelcomeLabel2.Caption :=
          'A newer version (VideoKing ' + InstalledVer + ') is already installed on your computer.' + #13#10 + #13#10 +
          'This setup is an older/legacy version (' + NewVer + '). Continuing will downgrade your installation.' + #13#10 + #13#10 +
          'Click Next to continue anyway, or Cancel to keep VideoKing ' + InstalledVer + '.';
      end
      else
      begin
        WizardForm.WelcomeLabel1.Caption := 'VideoKing ' + InstalledVer + ' Is Already Installed';
        WizardForm.WelcomeLabel2.Caption :=
          'VideoKing ' + InstalledVer + ' is already installed on your computer.' + #13#10 + #13#10 +
          'Continuing will reinstall/repair VideoKing ' + NewVer +
          ' in your existing folder (your settings and playlists will be kept).' + #13#10 + #13#10 +
          'Click Next to continue, or Cancel to exit Setup.';
      end;
    end;
  end;
end;
