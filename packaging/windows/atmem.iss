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
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{code:NewPath}"; Tasks: path; Check: not IsAdminInstallMode and PathReadable
Root: HKLM; Subkey: "SYSTEM\CurrentControlSet\Control\Session Manager\Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{code:NewPath}"; Tasks: path; Check: IsAdminInstallMode and PathReadable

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

{ Never replace a Path that is there but cannot be read. }
function PathReadable: Boolean;
var Root: Integer; Key, Value: String;
begin
  PathKey(Root, Key);
  Result := RegQueryStringValue(Root, Key, 'Path', Value) or not RegValueExists(Root, Key, 'Path');
end;

{ The list of folders without ours, every other folder as it was. }
function Without(Value, Mine: String): String;
var At: Integer;
begin
  Result := Value;
  At := Pos(';' + Lowercase(Mine) + ';', ';' + Lowercase(Result) + ';');
  if At > 0 then Delete(Result, At, Length(Mine) + 1);
  if (At > 1) and (At > Length(Result)) and (Copy(Result, Length(Result), 1) = ';') then Delete(Result, Length(Result), 1);
end;

{ First, so that "atmem" starts this copy and not an older one from Python. For everyone, only from Program Files:
  a folder that any user can write to must not come before Windows' own. }
function NewPath(Param: String): String;
var Root: Integer; Key, Value, Mine: String;
begin
  PathKey(Root, Key);
  if not RegQueryStringValue(Root, Key, 'Path', Value) then Value := '';
  Mine := ExpandConstant('{app}');
  Value := Without(Value, Mine);
  if Value = '' then Result := Mine
  else if IsAdminInstallMode and (Pos(Lowercase(ExpandConstant('{commonpf}')) + '\', Lowercase(Mine)) <> 1) then Result := Value + ';' + Mine
  else Result := Mine + ';' + Value;
end;

function ExpandEnvironmentStrings(Source: String; Target: String; Size: Cardinal): Cardinal;
external 'ExpandEnvironmentStringsW@kernel32.dll stdcall';

function Expanded(Value: String): String;
var Size: Cardinal;
begin
  Size := ExpandEnvironmentStrings(Value, '', 0);
  Result := StringOfChar(' ', Size);
  Size := ExpandEnvironmentStrings(Value, Result, Size);
  if Size > 0 then Result := Copy(Result, 1, Size - 1) else Result := Value;
end;

{ Windows looks in the computer's folders, then in the user's. The atmem it finds before ours, or nothing. }
function OtherFirst: String;
var Machine, User, Rest, Item: String; At: Integer;
begin
  Result := '';
  if not RegQueryStringValue(HKLM, 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment', 'Path', Machine) then Machine := '';
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', User) then User := '';
  Rest := Expanded(Machine + ';' + User) + ';';
  while Rest <> '' do
  begin
    At := Pos(';', Rest);
    Item := RemoveBackslashUnlessRoot(Trim(Copy(Rest, 1, At - 1)));
    Delete(Rest, 1, At);
    if Item = '' then Continue;
    if CompareText(Item, ExpandConstant('{app}')) = 0 then Exit;
    if FileExists(Item + '\atmem.exe') then Result := Item + '\atmem.exe'
    else if FileExists(Item + '\atmem.bat') then Result := Item + '\atmem.bat'
    else if FileExists(Item + '\atmem.cmd') then Result := Item + '\atmem.cmd';
    if Result <> '' then Exit;
  end;
end;

function Quiet: Boolean;
var I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/VERYSILENT') = 0 then Result := True;
end;

procedure CurStepChanged(Step: TSetupStep);
var Other: String;
begin
  if (Step = ssDone) and not Here and WizardIsTaskSelected('path') then
  begin
    Other := OtherFirst;
    if Other <> '' then
    begin
      Log('Another atmem comes first: ' + Other);
      if not Quiet then
        SuppressibleMsgBox('AtMem {#Version} is installed, but typing atmem starts another copy:' + #13#10 + Other + #13#10#13#10 +
          'To use this one, type its full path instead of atmem:' + #13#10 + '"' + ExpandConstant('{app}\atmem.exe') + '"' + #13#10#13#10 +
          'Or ask the administrator of this computer to rename the other copy.', mbInformation, MB_OK, IDOK);
    end;
  end;
  if (Step = ssPostInstall) and (Here or WizardIsTaskSelected('portable')) then
  begin
    SaveStringToFile(ExpandConstant('{app}\portable'), 'AtMem keeps its memory in the data folder here.' + #13#10, False);
    SaveStringToFile(ExpandConstant('{app}\.gitignore'), '*' + #13#10, False);
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var Root: Integer; Key, Value, Left: String;
begin
  if Step <> usPostUninstall then Exit;
  DeleteFile(ExpandConstant('{app}\portable'));
  DeleteFile(ExpandConstant('{app}\.gitignore'));
  PathKey(Root, Key);
  if not RegQueryStringValue(Root, Key, 'Path', Value) then Exit;
  Left := Without(Value, ExpandConstant('{app}'));
  if Left <> Value then RegWriteExpandStringValue(Root, Key, 'Path', Left);
end;
