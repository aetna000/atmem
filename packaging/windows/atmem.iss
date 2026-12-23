; The Windows installer: for one user, one folder, or everyone. Only "everyone" needs an administrator.
;   atmem-setup-windows-x64.exe /SILENT /CURRENTUSER          for you
;   atmem-setup-windows-x64.exe /SILENT /CURRENTUSER /HERE    in .atmem-app of the current folder, memory included
;   atmem-setup-windows-x64.exe /VERYSILENT /ALLUSERS         for everyone (IT)
#ifndef Version
  #error Version is required
#endif
[Setup]
AppId={code:Id}
AppName=AtMem
AppVersion={#Version}
AppVerName=AtMem {#Version}
AppPublisher=AtMem
AppPublisherURL=https://atmem.ai
AppSupportURL=https://atmem.ai/docs/
VersionInfoVersion={#FileVersion}
DefaultDirName={code:Folder}
UsePreviousAppDir=no
UsePreviousLanguage=no
UsePreviousSetupType=no
UsePreviousPrivileges=no
UsePreviousTasks=no
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
ChangesEnvironment=yes
CloseApplications=no
Compression=lzma2/max
SolidCompression=yes
LicenseFile={#Source}\LICENSE.txt
OutputDir={#Output}
OutputBaseFilename=atmem-setup-windows-x64
UninstallDisplayName=AtMem{code:NameSuffix}
WizardStyle=modern

[Tasks]
Name: path; Description: "Let me type atmem in any terminal"; Check: not Here
Name: portable; Description: "Keep the memory in this folder too, not in my user folder"; Flags: unchecked; Check: not Here

[InstallDelete]
; An update must not mix two versions of the program. Memory is never in this folder.
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Registry]
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Tasks: path; Check: not IsAdminInstallMode and NewOnPath
Root: HKLM; Subkey: "SYSTEM\CurrentControlSet\Control\Session Manager\Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Tasks: path; Check: IsAdminInstallMode and NewOnPath

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"

[Messages]
FinishedLabel=AtMem is installed. Open a new terminal and run the setup command shown on https://atmem.ai/account/

[Code]
function Here: Boolean;
var I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/HERE') = 0 then Result := True;
end;

function Folder(Param: String): String;
begin
  if Here then Result := AddBackslash(GetCurrentDir) + '.atmem-app'
  else Result := ExpandConstant('{autopf}\AtMem');
end;

{ Each folder copy is its own program in Windows' list, so one never removes another. }
function Id(Param: String): String;
begin
  if Here then Result := 'AtMem-' + Copy(GetSHA256OfUnicodeString(Lowercase(GetCurrentDir)), 1, 12)
  else Result := 'AtMem';
end;

function NameSuffix(Param: String): String;
begin
  if Here then Result := ' in ' + GetCurrentDir else Result := '';
end;

procedure PathKey(var Root: Integer; var Key: String);
begin
  if IsAdminInstallMode then begin Root := HKLM; Key := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'; end
  else begin Root := HKCU; Key := 'Environment'; end;
end;

function NewOnPath: Boolean;
var Root: Integer; Key, Value: String;
begin
  PathKey(Root, Key);
  if not RegQueryStringValue(Root, Key, 'Path', Value) then Value := '';
  Result := Pos(';' + Lowercase(ExpandConstant('{app}')) + ';', ';' + Lowercase(Value) + ';') = 0;
end;

procedure CurStepChanged(Step: TSetupStep);
begin
  if (Step = ssPostInstall) and (Here or WizardIsTaskSelected('portable')) then
  begin
    SaveStringToFile(ExpandConstant('{app}\portable'), 'AtMem keeps its memory in the data folder here.' + #13#10, False);
    SaveStringToFile(ExpandConstant('{app}\.gitignore'), '*' + #13#10, False);
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var Root: Integer; Key, Value, Mine: String; At: Integer;
begin
  if Step <> usPostUninstall then Exit;
  DeleteFile(ExpandConstant('{app}\portable'));
  DeleteFile(ExpandConstant('{app}\.gitignore'));
  PathKey(Root, Key);
  if not RegQueryStringValue(Root, Key, 'Path', Value) then Exit;
  Mine := ';' + ExpandConstant('{app}');
  At := Pos(Lowercase(Mine) + ';', Lowercase(Value) + ';');
  if At > 0 then
  begin
    Delete(Value, At, Length(Mine));
    RegWriteExpandStringValue(Root, Key, 'Path', Value);
  end;
end;
