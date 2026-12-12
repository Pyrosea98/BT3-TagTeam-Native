[Setup]
AppId=BT3TagTeam-Update-v05
AppName=BT3 Tag Team — Update
AppVersion=0.5.alpha.esencia.nightly-20261211
VersionInfoVersion=0.5.0.5
DefaultDirName={localappdata}\Programs\BT3TagTeam-v041
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=payload\assets\BT3TagTeam.ico
OutputDir=release
OutputBaseFilename=BT3-TagTeam-v0.5.alpha.esencia.nightly-20261211-Windows-Update-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern dark
DisableProgramGroupPage=yes
DisableReadyPage=no
CreateAppDir=yes
DisableDirPage=no
UsePreviousAppDir=no
AppendDefaultDirName=no
CreateUninstallRegKey=no
Uninstallable=no
DirExistsWarning=no
[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
[Files]
Source: "update\payload\*"; DestDir: "{tmp}\bt3-update\payload"; Flags: ignoreversion recursesubdirs createallsubdirs deleteafterinstall nocompression
Source: "payload\update_ui.py"; DestDir: "{tmp}\bt3-update"; Flags: deleteafterinstall
Source: "payload\update_engine.py"; DestDir: "{tmp}\bt3-update"; Flags: deleteafterinstall
Source: "payload\nightly_channel.py"; DestDir: "{tmp}\bt3-update"; Flags: deleteafterinstall
Source: "payload\channel_updates.py"; DestDir: "{tmp}\bt3-update"; Flags: deleteafterinstall
Source: "payload\dragon_rewards.py"; DestDir: "{tmp}\bt3-update"; Flags: deleteafterinstall
[Code]
var UpdateFailed: Boolean; DragonPage: TInputOptionWizardPage;
procedure InitializeWizard;
begin
  if ActiveLanguage = 'spanish' then begin
    DragonPage := CreateInputOptionPage(wpSelectDir,'Recompensas de deseos','Los desbloqueos de deseos se reinician una sola vez.','El resto del progreso se conserva. Después podrás usar Desbloquear todo en Opciones.',True,False);
    DragonPage.Add('Activar la progresión de deseos');
  end else begin
    DragonPage := CreateInputOptionPage(wpSelectDir,'Wish rewards','Wish unlocks are reset once.','Other progress is preserved. Unlock everything remains available in Options.',True,False);
    DragonPage.Add('Enable wish progression');
  end;
  DragonPage.SelectedValueIndex := 0;
end;
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then begin
    if not FileExists(ExpandConstant('{app}\runtime\pythonw.exe')) or not FileExists(ExpandConstant('{app}\release-profile.json')) then begin
      MsgBox('Choose your existing BT3 Tag Team installation. / Elige tu instalación existente de BT3 Tag Team.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var ResultCode: Integer; Args: String;
begin
  if CurStep = ssPostInstall then begin
    UpdateFailed := True;
    Log('Update target: '+ExpandConstant('{app}'));
    Args := '-B "'+ExpandConstant('{tmp}\bt3-update\update_engine.py')+'" "'+ExpandConstant('{app}')+'" --bundle "'+ExpandConstant('{tmp}\bt3-update\payload')+'"';
    if not Exec(ExpandConstant('{app}\runtime\python.exe'), Args, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      RaiseException('Could not start updater. / No se pudo iniciar la actualización.');
    if ResultCode <> 0 then
      RaiseException('Update stopped safely. Close the game and verify this is a supported installation. Saves are preserved. / Actualización detenida. Cierra el juego y verifica la instalación. Se conservan las partidas.');
    Args := '-B "'+ExpandConstant('{tmp}\bt3-update\dragon_rewards.py')+'" "'+ExpandConstant('{app}')+'" ';
    Args := Args+'migrate';
    if not Exec(ExpandConstant('{app}\runtime\python.exe'), Args, ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      RaiseException('No se pudo abrir la partida / Could not open save.');
    if ResultCode <> 0 then RaiseException('Revisa el perfil y reintenta / Check the profile and retry.');
    UpdateFailed := False;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not FileExists(ExpandConstant('{app}\runtime\python.exe')) or not FileExists(ExpandConstant('{app}\release-profile.json')) then
    Result := 'Select an existing supported installation. / Elige una instalación existente compatible.';
end;
function GetCustomSetupExitCode: Integer;
begin
  if UpdateFailed then Result := 1 else Result := 0;
end;
