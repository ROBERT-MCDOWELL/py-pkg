@echo off
rem a Windows target's wheels, built with pytorch\build-torch-vulkan.cmd (torch.yml, torch-part.yml). Into $GITHUB_OUTPUT:
rem paths, the wheels there are, and missing, one there is not. env: TORCH, AUDIO, CODEC, PYS, TARGET, PLAT, SUFFIX, FORCE,
rem BUILD_ROOT, JOBS (the last two may be empty), GITHUB_WORKSPACE, GITHUB_OUTPUT
set "ROOT=%BUILD_ROOT%"
rem at the root of the runner's drive: a service's profile is too deep for torch's paths
if not defined ROOT set "ROOT=%GITHUB_WORKSPACE:~0,2%\py-pkg-build"
set "ROOT=%ROOT%\torch"
rem an empty BUILD_JOBS: the script's own default
if "%JOBS%"=="" set "JOBS="
rem windows-<arch>-<backend>
for /f "tokens=3 delims=-" %%b in ("%TARGET%") do set "BACKEND=%%b"
set "FORCEFLAG="
if "%FORCE%"=="true" set "FORCEFLAG=--force"
set "BUILD=pytorch\build-torch-vulkan.cmd --torch %TORCH% --torchaudio %AUDIO% --torchcodec %CODEC% --py "%PYS%" --backend %BACKEND% --suffix %SUFFIX% --root "%ROOT%" %FORCEFLAG%"
rem torchcodec on its own: when it fails the hours of the other two are published all the same, and the next run only
rem builds torchcodec
call %BUILD% --pkgs "torch torchaudio"
if errorlevel 1 exit /b 1
call %BUILD% --pkgs torchcodec
if errorlevel 1 echo ::warning::torchcodec %CODEC%+%SUFFIX% %PLAT% not built
set "DIST=%ROOT%\dist\%TARGET%"
set "MISSING="
>>"%GITHUB_OUTPUT%" echo paths^<^<EOF
for %%p in (torch-%TORCH% torchaudio-%AUDIO% torchcodec-%CODEC%) do (
  set "F="
  for %%f in ("%DIST%\%%p+%SUFFIX%-*-%PLAT%.whl") do (
    set "F=1"
    >>"%GITHUB_OUTPUT%" echo %%~ff
  )
  if not defined F set "MISSING=%%p+%SUFFIX% %PLAT%"
)
>>"%GITHUB_OUTPUT%" echo EOF
if defined MISSING >>"%GITHUB_OUTPUT%" echo missing=%MISSING%
exit /b 0
