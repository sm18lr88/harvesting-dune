; Windows installer for harvesting-dune (Inno Setup 6). Build: iscc /DAppVersion=1.2.3 installer\harvesting-dune.iss
; The output goes to dist\harvesting-dune-setup-<version>.exe.
;
; The installer copies the program files, then runs scripts\install.ps1. That script installs the
; Python environment with uv (uv gets Python by itself) and, if the "autorun" task is selected,
; registers the start with the gaming.tools companion. It installs for the current user only and
; needs no administrator rights. The uninstaller removes autorun and the program files. It keeps
; the learned data in the "data" folder.

#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif

[Setup]
AppId={{8C1B2F6E-5D0A-4B7E-9E2A-D4E7A1C3F901}
AppName=harvesting-dune
AppVersion={#AppVersion}
AppVerName=harvesting-dune {#AppVersion}
AppPublisher=sm18lr88
AppPublisherURL=https://github.com/sm18lr88/harvesting-dune
DefaultDirName={localappdata}\Programs\harvesting-dune
DisableProgramGroupPage=yes
DisableReadyPage=no
PrivilegesRequired=lowest
; 64-bit mode: {sys} is then the 64-bit System32, so install.ps1 runs in 64-bit PowerShell and finds the
; companion in C:\Program Files (a 32-bit PowerShell sees C:\Program Files (x86) there)
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=harvesting-dune-setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
CloseApplications=no
UninstallDisplayName=harvesting-dune
MinVersion=10.0

[Tasks]
Name: "autorun"; Description: "Start harvesting-dune together with the gaming.tools companion (recommended)"
Name: "restartcompanion"; Description: "Restart the companion now (necessary if the companion is open)"; Flags: unchecked

[Files]
Source: "..\src\*"; DestDir: "{app}\src"; Excludes: "__pycache__,*.pyc"; Flags: recursesubdirs ignoreversion
; only the user scripts ($UserScripts in scripts\app-files.ps1, as the zip): admin and dev scripts stay out
Source: "..\scripts\install.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\install-autorun.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\companion-autorun.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\companion-path.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\doctor.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\uv-setup.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\app-files.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\guild-key.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\scripts\update.ps1"; DestDir: "{app}\scripts"; Flags: ignoreversion
Source: "..\docs\*"; DestDir: "{app}\docs"; Flags: recursesubdirs ignoreversion
Source: "..\pyproject.toml"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\uv.lock"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "{app}\README.md"; Description: "Open the README"; Flags: postinstall shellexec skipifsilent unchecked

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\install.ps1"" -Uninstall"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveAutorun"

[UninstallDelete]
; the environment that install.ps1 created; the learned data in {app}\data stays
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\src"

[Code]
var
  SetupExitCode: Integer;  // non-zero when install.ps1 failed; becomes setup's exit code

function SetupArgs(): String;
begin
  Result := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\scripts\install.ps1') + '" -InstallUv';
  if not WizardIsTaskSelected('autorun') then
    Result := Result + ' -NoAutorun';
  if WizardIsTaskSelected('restartcompanion') then
    Result := Result + ' -RestartCompanion';
  // silent: nobody answers the key prompt, so fail fast; the key comes from HARVESTING_DUNE_KEY
  if WizardSilent then
    Result := Result + ' -NonInteractive';
  // /SYNCSERVER= and /CAFILE=: the release test checks its key with a throwaway local guild server
  if ExpandConstant('{param:SyncServer}') <> '' then
    Result := Result + ' -SyncServer "' + ExpandConstant('{param:SyncServer}') + '"';
  if ExpandConstant('{param:CaFile}') <> '' then
    Result := Result + ' -CaFile "' + ExpandConstant('{param:CaFile}') + '"';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code, Show: Integer;
begin
  if CurStep <> ssPostInstall then
    exit;
  WizardForm.StatusLabel.Caption := 'Installing the detector environment. The first time, this downloads Python...';
  // a silent install (such as the build's installer test) shows no window; install.log has the output
  if WizardSilent then
    Show := SW_HIDE
  else
    Show := SW_SHOW;
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), SetupArgs(), ExpandConstant('{app}'),
              Show, ewWaitUntilTerminated, Code) or (Code <> 0) then
  begin
    SetupExitCode := Code;
    if SetupExitCode = 0 then
      SetupExitCode := 1;
    SuppressibleMsgBox('The setup of the detector did not complete (exit code ' + IntToStr(Code) + ').' + #13#10 + #13#10 +
      'Read ' + ExpandConstant('{app}\data\install.log') + '.' + #13#10 +
      'For a full check, run scripts\doctor.ps1 in ' + ExpandConstant('{app}') + '.',
      mbError, MB_OK, IDOK);
  end;
end;

// a suppressed message box alone would let a silent or scripted install report success
function GetCustomSetupExitCode(): Integer;
begin
  Result := SetupExitCode;
end;
