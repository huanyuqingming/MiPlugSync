#define MyAppName "MiPlugSync"
#define MyAppPublisher "MiPlugSync"
#define MyAppExeName "MiPlugSync.exe"
#define MyServiceName "MiPlugSyncSvc"
#define MyTaskName "MiPlugSyncTray"

#include "..\build\version.iss"

[Setup]
AppId={{7D4E2C56-91A4-4F8B-BC1E-6A2F0D93D574}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/huanyuqingming/MiPlugSync
AppSupportURL=https://github.com/huanyuqingming/MiPlugSync/issues
AppUpdatesURL=https://github.com/huanyuqingming/MiPlugSync/releases
LicenseFile=..\LICENSE
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0
OutputDir=..\release
OutputBaseFilename={#OutputBaseFilename}
SetupIconFile=..\assets\logo.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no

[Languages]
Name: "chinesesimplified"; MessagesFile: "Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务"; Flags: checkedonce
Name: "launch"; Description: "安装完成后启动 MiPlugSync"; GroupDescription: "附加任务"; Flags: checkedonce

[Files]
Source: "..\dist\MiPlugSync\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Flags: nowait skipifsilent; Tasks: launch

[Code]
procedure StopOldGui;
var
  ResultCode: Integer;
begin
  { Ask the existing single-instance GUI to stop the service and exit cleanly. }
  if FileExists(ExpandConstant('{app}\MiPlugSync.exe')) then
    Exec(ExpandConstant('{app}\MiPlugSync.exe'), '--exit', ExpandConstant('{app}'), SW_HIDE, ewNoWait, ResultCode);
  Sleep(500);
  { Fallback for a hung or older GUI process. Exit code is intentionally ignored. }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM MiPlugSync.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(200);
end;

function ServiceExists: Boolean;
var
  ResultCode: Integer;
begin
  Result := Exec(ExpandConstant('{sys}\sc.exe'), 'query MiPlugSyncSvc', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

procedure RemoveOldService;
var
  ResultCode: Integer;
  I: Integer;
begin
  if not ServiceExists then
    Exit;

  { The packaged uninstall command waits for the service's bounded stop deadline. }
  if FileExists(ExpandConstant('{app}\MiPlugSyncService.exe')) then
    Exec(ExpandConstant('{app}\MiPlugSyncService.exe'), 'uninstall', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode)
  else
  begin
    Exec(ExpandConstant('{sys}\sc.exe'), 'stop MiPlugSyncSvc', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    for I := 1 to 100 do
    begin
      if not ServiceExists then
        Break;
      Exec(ExpandConstant('{sys}\sc.exe'), 'query MiPlugSyncSvc', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      if ResultCode <> 0 then
        Break;
      { A stopped service can still be present until SCM deletes it; retry delete below. }
      Sleep(100);
    end;
    Exec(ExpandConstant('{sys}\sc.exe'), 'delete MiPlugSyncSvc', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(500);
  end;

  if ServiceExists then
    RaiseException('无法停止并移除旧版 MiPlugSync 服务，请重启后重试安装。');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopOldGui;
  RemoveOldService;
  Result := '';
end;

procedure CreateTrayTask;
var
  ResultCode: Integer;
  TaskCommand: String;
begin
  TaskCommand := ExpandConstant('/Create /TN MiPlugSyncTray /TR "\"{app}\MiPlugSync.exe\" --minimized" /SC ONLOGON /RL LIMITED /F');
  if not Exec(ExpandConstant('{sys}\schtasks.exe'), TaskCommand, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
    RaiseException('无法创建开机启动任务 MiPlugSyncTray。');
end;

procedure WaitForServiceRunning;
var
  ResultCode: Integer;
  I: Integer;
begin
  for I := 1 to 50 do
  begin
    if Exec(ExpandConstant('{app}\MiPlugSyncService.exe'), 'status', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0) then
      Exit;
    Sleep(100);
  end;
  RaiseException('MiPlugSync 服务启动后未进入 Running 状态，请检查 %ProgramData%\MiPlugSync\logs。');
end;

procedure InstallAndStartService;
var
  ResultCode: Integer;
begin
  if not Exec(ExpandConstant('{app}\MiPlugSyncService.exe'), 'install', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
    RaiseException('MiPlugSync 服务安装失败。');
  if not Exec(ExpandConstant('{app}\MiPlugSyncService.exe'), 'start', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
    RaiseException('MiPlugSync 服务启动失败。');
  WaitForServiceRunning;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    InstallAndStartService;
    CreateTrayTask;
  end;
end;

procedure RemoveTrayTask;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/Delete /TN MiPlugSyncTray /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure UninstallService;
var
  ResultCode: Integer;
begin
  if FileExists(ExpandConstant('{app}\MiPlugSyncService.exe')) then
  begin
    if not Exec(ExpandConstant('{app}\MiPlugSyncService.exe'), 'uninstall', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
      RaiseException('MiPlugSync 服务卸载失败。');
  end
  else
  begin
    Exec(ExpandConstant('{sys}\sc.exe'), 'stop MiPlugSyncSvc', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    Sleep(3500);
    Exec(ExpandConstant('{sys}\sc.exe'), 'delete MiPlugSyncSvc', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    if ServiceExists then
      RaiseException('无法删除旧版 MiPlugSync 服务。');
  end;
end;

function InitializeUninstall(): Boolean;
begin
  StopOldGui;
  Result := True;
end;

function ShouldDeleteData: Boolean;
var
  CommandTail: String;
begin
  CommandTail := UpperCase(GetCmdTail());
  Result := Pos('/DELETEDATA', CommandTail) > 0;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    RemoveTrayTask;
    UninstallService;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{commonappdata}\MiPlugSync');
    if DirExists(DataDir) then
    begin
      if ShouldDeleteData then
        DelTree(DataDir, True, True, True)
      else if not UninstallSilent() then
      begin
        if MsgBox(
          '是否执行纯净卸载，同时删除配置、设备 Token 与运行日志？' + #13#10 + #13#10 +
          '目录：' + DataDir + #13#10 +
          '选择「是」将彻底清除所有数据；选择「否」将保留配置以便日后重装恢复。',
          mbConfirmation,
          MB_YESNO or MB_DEFBUTTON2
        ) = IDYES then
          DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
