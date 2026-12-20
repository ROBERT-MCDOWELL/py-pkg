@echo off
rem build-zonos2.cmd - the e2a zonos2-server packages for Windows x64 and arm64 (zonos2.cpp, Zyphra), built natively on
rem each: windows-x64-cpu-avx2 / -cpu-sse42 / -vulkan and windows-arm64-cpu / -cpu-v82 / -vulkan with clang-cl,
rem windows-x64-cuda12 / -cuda13 with MSVC + nvcc.
rem Each lands as zonos2-server-<target>.zip in the zonos2.cpp folder, named like e2a downloads it from the zonos2
rem release of py-pkg. Runs from any command prompt: it loads the Visual Studio C++ environment itself (vswhere +
rem vcvarsall). Linux and macOS: build-zonos2.sh. build-zonos2.cmd --help for the options, --list for this machine.
setlocal EnableExtensions DisableDelayedExpansion
if not defined TAG set "TAG=v0.5.2"
if not defined SRC set "SRC=%CD%\zonos2.cpp"
if not defined TOOLS set "TOOLS=%CD%\zonos2-tools"
if not defined JOBS set "JOBS=%NUMBER_OF_PROCESSORS%"
if not defined CLEAN set "CLEAN=0"
if not defined INSTALL set "INSTALL=1"
if not defined INSTALL_BT set "INSTALL_BT=0"
if not defined CUDA12 set "CUDA12=12.8.1"
if not defined CUDA13 set "CUDA13=13.0.2"
if not defined ARCHS12 set "ARCHS12=50-real;52-real;60-real;61-real;70-real;75-real;80-real;86-real;89-real;90-real;100-real;120"
if not defined ARCHS13 set "ARCHS13=75-real;80-real;86-real;89-real;90-real;100-real;120"
set "ALL=windows-x64-cpu-avx2 windows-x64-cpu-sse42 windows-x64-vulkan windows-x64-cuda12 windows-x64-cuda13"
set "LIST=0"
set "ONLY="
:args
if "%~1"=="" goto :args_done
if /i "%~1"=="-l" (set "LIST=1" & shift & goto :args)
if /i "%~1"=="--list" (set "LIST=1" & shift & goto :args)
if /i "%~1"=="--clean" (set "CLEAN=1" & shift & goto :args)
if /i "%~1"=="--no-install" (set "INSTALL=0" & shift & goto :args)
if /i "%~1"=="--install-buildtools" (set "INSTALL_BT=1" & shift & goto :args)
if /i "%~1"=="-h" goto :usage
if /i "%~1"=="--help" goto :usage
if /i "%~1"=="/?" goto :usage
if /i "%~1"=="--only" (set "OPT=ONLY" & goto :value)
if /i "%~1"=="--tag" (set "OPT=TAG" & goto :value)
if /i "%~1"=="--src" (set "OPT=SRC" & goto :value)
if /i "%~1"=="--tools" (set "OPT=TOOLS" & goto :value)
if /i "%~1"=="--jobs" (set "OPT=JOBS" & goto :value)
if /i "%~1"=="--cuda12" (set "OPT=CUDA12" & goto :value)
if /i "%~1"=="--cuda13" (set "OPT=CUDA13" & goto :value)
if /i "%~1"=="--archs12" (set "OPT=ARCHS12" & goto :value)
if /i "%~1"=="--archs13" (set "OPT=ARCHS13" & goto :value)
echo unknown option: %~1 - see --help
exit /b 1
:value
if "%~2"=="" (echo %~1 needs a value - see --help & exit /b 1)
set "%OPT%=%~2"
shift
shift
goto :args
:args_done
rem each machine builds its own packages, natively: x64 the CPU, Vulkan and CUDA ones, arm64 the CPU and Vulkan ones
rem (ggml's ARM code takes clang-cl only, while nvcc takes only MSVC's cl as host compiler)
set "HA=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "HA=%PROCESSOR_ARCHITEW6432%"
set "HOSTA="
if /i "%HA%"=="AMD64" set "HOSTA=x64"
if /i "%HA%"=="ARM64" set "HOSTA=arm64"
if not defined HOSTA (echo build-zonos2.cmd builds the Windows packages on a Windows x64 or arm64 machine, this one is %HA% & exit /b 1)
rem this machine's triple (clang-cl's target, uv's wheels), its MSVC component and clang-cl folder in Visual Studio,
rem and its LunarG Vulkan SDK platform
set "TRIPLE=x86_64-pc-windows-msvc"
set "VSTOOLS=Microsoft.VisualStudio.Component.VC.Tools.x86.x64"
set "LLVMDIR=x64"
set "VKPLAT=windows"
if "%HOSTA%"=="arm64" set "ALL=windows-arm64-cpu windows-arm64-cpu-v82 windows-arm64-vulkan"
if "%HOSTA%"=="arm64" set "TRIPLE=aarch64-pc-windows-msvc"
if "%HOSTA%"=="arm64" set "VSTOOLS=Microsoft.VisualStudio.Component.VC.Tools.ARM64"
if "%HOSTA%"=="arm64" set "LLVMDIR=ARM64"
if "%HOSTA%"=="arm64" set "VKPLAT=warm"
for %%r in ("%SRC%") do set "SRC=%%~fr"
for %%r in ("%TOOLS%") do set "TOOLS=%%~fr"
call :vs_env
call :find_sdk
call :llvm_path
if "%LIST%"=="1" goto :list
goto :build
:usage
echo build-zonos2.cmd - the e2a zonos2-server packages for Windows, built natively: the x64 ones on Windows x64, the
echo arm64 ones on Windows arm64. Each target is packed as zonos2-server-^<target^>.zip in the zonos2.cpp folder.
echo.
echo Targets on Windows x64
echo   windows-x64-cpu-avx2   CPU, AVX2/FMA/F16C, clang-cl, static C runtime: system DLLs only, Windows 10+
echo   windows-x64-cpu-sse42  same, SSE4.2, for CPUs without AVX2
echo   windows-x64-vulkan     GPU via Vulkan (NVIDIA, AMD, Intel), CPU part SSE4.2, clang-cl, the LunarG SDK's glslc
echo                          and vulkan-1.lib; users need only their GPU driver, which brings vulkan-1.dll
echo   windows-x64-cuda12     GPU via CUDA 12 (Maxwell to Blackwell, driver 525+), CPU part SSE4.2, MSVC + nvcc;
echo                          CUDA runtime, cuBLAS and the VC++ runtime bundled next to the exe: driver only for users
echo   windows-x64-cuda13     GPU via CUDA 13 (Turing to Blackwell, driver 580+), same
echo Targets on Windows arm64
echo   windows-arm64-cpu      CPU, ARMv8.0, clang-cl, static C runtime: system DLLs only, Windows 10+
echo   windows-arm64-cpu-v82  same, ARMv8.2 + dotprod + fp16 (Snapdragon 850 and newer: 7c, 8cx, X)
echo   windows-arm64-vulkan   GPU via Vulkan (Qualcomm Adreno), CPU part ARMv8.0, clang-cl, the LunarG arm64 SDK's
echo                          glslc and vulkan-1.lib; users need only their GPU driver (Snapdragon X), or on older
echo                          Snapdragons Microsoft's OpenCL, OpenGL, and Vulkan Compatibility Pack
echo No GPU is needed to build any of them.
echo.
echo Options                     [environment variable]   default
echo   -l, --list                what this machine can build now, nothing built
echo   --only "T1 T2"            build these targets only     [ONLY]      every target
echo   --tag vX.Y.Z              zonos2.cpp release to build  [TAG]       v0.5.2
echo   --src DIR                 zonos2.cpp tree, cloned if missing  [SRC]   .\zonos2.cpp
echo   --tools DIR               CUDA toolkits and build venv [TOOLS]     .\zonos2-tools
echo   --jobs N                  parallel compile jobs        [JOBS]      all cores
echo   --clean                   delete build-^<target^> after packing  [CLEAN=1]
echo   --cuda12 / --cuda13 VER   CUDA releases used           [CUDA12 / CUDA13]   12.8.1 / 13.0.2
echo   --archs12 / --archs13 "LIST"  CUDA architectures       [ARCHS12 / ARCHS13]
echo   --no-install              install nothing: no clang-cl, no Vulkan SDK, no CUDA download  [INSTALL=0]
echo   --install-buildtools      no Visual Studio yet: install the 2022 Build Tools with C++ and clang-cl via winget
echo   NVCC_ALLOW_UNSUPPORTED=1  let nvcc accept a Visual Studio newer than its CUDA release supports
echo.
echo Needs
echo   every target: git, curl and PowerShell (both part of Windows 10+), Visual Studio 2022 C++ build tools for
echo     this machine: x64, or ARM64 on arm64
echo   cpu and vulkan: the "C++ Clang tools for Windows" component of Visual Studio, added by this script when
echo     missing through the Visual Studio Installer - one UAC prompt
echo   vulkan: the LunarG Vulkan SDK for this machine (x64 or arm64), installed by this script when missing
echo   cuda12 / cuda13: the CUDA compiler, runtime and cuBLAS, downloaded by this script into --tools from NVIDIA's
echo     redistributable archives - checksums verified, no installer, no driver, no admin rights, about 3 GB each
echo   cmake and ninja come from a venv this script makes with uv, installed when missing
exit /b 0
:list
echo targets on this Windows %HOSTA% machine:
for %%t in (%ALL%) do call :list_one %%t
exit /b 0
:list_one
call :missing %1
set "NOTE=ready"
if defined MISS set "NOTE=missing:%MISS:~0,-1% - see --help"
call :install_note %1
set "NAME=%~1                         "
echo   %NAME:~0,24% %NOTE%%INOTE%
exit /b 0
:install_note
set "INOTE="
if defined MISS exit /b 0
if /i not "%~1"=="windows-x64-cuda12" if /i not "%~1"=="windows-x64-cuda13" call :clang_ok || set "INOTE= - adds clang-cl to Visual Studio first"
if /i "%~1"=="windows-x64-vulkan" if not exist "%VULKAN_SDK%\Bin\glslc.exe" set "INOTE=%INOTE% - installs the Vulkan SDK first"
if /i "%~1"=="windows-arm64-vulkan" if not exist "%VULKAN_SDK%\Bin\glslc.exe" set "INOTE=%INOTE% - installs the Vulkan SDK first"
if /i "%~1"=="windows-x64-cuda12" if not exist "%TOOLS%\cuda-%CUDA12%\bin\nvcc.exe" set "INOTE= - downloads CUDA %CUDA12% first"
if /i "%~1"=="windows-x64-cuda13" if not exist "%TOOLS%\cuda-%CUDA13%\bin\nvcc.exe" set "INOTE= - downloads CUDA %CUDA13% first"
exit /b 0
:missing
rem sets MISS to what target %1 lacks on this machine, each item comma-terminated; empty when it can be built
set "MISS="
where git >nul 2>&1 || set "MISS=%MISS% git,"
where curl >nul 2>&1 || set "MISS=%MISS% curl,"
where cl >nul 2>&1 || set "MISS=%MISS% Visual Studio C++ build tools for %HOSTA%,"
if defined VSCMD_ARG_TGT_ARCH if /i not "%VSCMD_ARG_TGT_ARCH%"=="%HOSTA%" set "MISS=%MISS% a %HOSTA% Visual Studio environment - this one targets %VSCMD_ARG_TGT_ARCH%,"
if /i "%~1"=="windows-x64-cuda12" goto :miss_cuda12
if /i "%~1"=="windows-x64-cuda13" goto :miss_cuda13
call :clang_ok || call :can_add_clang || set "MISS=%MISS% clang-cl for %HOSTA% - C++ Clang tools for Windows,"
if /i not "%~1"=="windows-x64-vulkan" if /i not "%~1"=="windows-arm64-vulkan" exit /b 0
if "%INSTALL%"=="1" exit /b 0
if not exist "%VULKAN_SDK%\Bin\glslc.exe" set "MISS=%MISS% LunarG Vulkan SDK,"
exit /b 0
:miss_cuda12
if "%INSTALL%"=="0" if not exist "%TOOLS%\cuda-%CUDA12%\bin\nvcc.exe" set "MISS=%MISS% CUDA %CUDA12% in %TOOLS%,"
exit /b 0
:miss_cuda13
if "%INSTALL%"=="0" if not exist "%TOOLS%\cuda-%CUDA13%\bin\nvcc.exe" set "MISS=%MISS% CUDA %CUDA13% in %TOOLS%,"
exit /b 0
:build
set "TARGETS=%ALL%"
if defined ONLY set "TARGETS=%ONLY%"
if "%INSTALL_BT%"=="1" call :install_bt || exit /b 1
set "NEEDCLANG=0"
for %%t in (%TARGETS%) do if /i not "%%t"=="windows-x64-cuda12" if /i not "%%t"=="windows-x64-cuda13" set "NEEDCLANG=1"
if "%NEEDCLANG%"=="1" call :ensure_clang || exit /b 1
for %%t in (%TARGETS%) do call :check_target %%t || exit /b 1
call :tools_env || exit /b 1
call :source || exit /b 1
for %%t in (%TARGETS%) do call :build_one %%t || exit /b 1
echo [zonos2] done: the zips are in %SRC%
exit /b 0
:check_target
set "KNOWN=0"
for %%a in (%ALL%) do if /i "%%a"=="%~1" set "KNOWN=1"
if "%KNOWN%"=="0" (echo [zonos2] ERROR: %~1 is not a target of this Windows %HOSTA% machine - see --list & exit /b 1)
call :missing %1
if defined MISS goto :ct_missing
exit /b 0
:ct_missing
echo [zonos2] ERROR: %~1: missing:%MISS:~0,-1% - see --help
exit /b 1
:tools_env
if not exist "%TOOLS%" mkdir "%TOOLS%"
where uv >nul 2>&1 && goto :have_uv
echo [zonos2] installing uv
powershell -NoProfile -ExecutionPolicy Bypass -c "$env:UV_NO_MODIFY_PATH=1; irm https://astral.sh/uv/install.ps1 | iex" || (echo [zonos2] ERROR: uv install failed & exit /b 1)
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
:have_uv
if not exist "%TOOLS%\zbuild\Scripts\python.exe" uv venv -q "%TOOLS%\zbuild" || exit /b 1
rem this machine's cmake and ninja whatever the venv's Python is, and cmake's own binary ahead of its Python launcher:
rem on arm64 the venv may get an x64 Python, whose emulated cmake would see an AMD64 machine and set ggml up for x86
uv pip install -q --python "%TOOLS%\zbuild\Scripts\python.exe" --python-platform %TRIPLE% cmake ninja || exit /b 1
set "PATH=%TOOLS%\zbuild\Lib\site-packages\cmake\data\bin;%TOOLS%\zbuild\Scripts;%PATH%"
exit /b 0
:source
if not exist "%SRC%\.git" git clone --depth 1 -b %TAG% --recurse-submodules --shallow-submodules https://github.com/Zyphra/zonos2.cpp "%SRC%" || exit /b 1
rem a tree cloned without --recurse-submodules, or copied, has an empty ggml folder: fetch the pinned ggml
if not exist "%SRC%\ggml\CMakeLists.txt" git -C "%SRC%" submodule update --init --recursive --depth 1
if not exist "%SRC%\ggml\CMakeLists.txt" goto :src_noggml
rem the ggml of zonos2.cpp v0.5.2 builds ggml_vld1q_u32 (ARM NEON) the MSVC way under clang-cl too, which fills the
rem vector wrongly ({a, c, 0, 0} instead of {a, b, c, d}) in the IQ3 / IQ1_M kernels of the arm64 builds, silently:
rem ggml's later fix, MSVC proper only (no effect on x64, the macro is ARM only)
call :neon_patch "%SRC%\ggml\src\ggml-cpu\ggml-cpu-impl.h" || exit /b 1
rem zonos2.cpp v0.5.2 only looks for a discrete GPU, but ggml reports integrated Vulkan GPUs (Intel / AMD laptops) as
rem IGPU, so those ran on CPU: take an integrated GPU when there is no discrete one - same patch as build-zonos2.sh
findstr /c:"DEVICE_TYPE_IGPU" "%SRC%\src\zonos2.cpp" >nul && exit /b 0
call :igpu_patch "%SRC%\src\zonos2.cpp" || exit /b 1
call :igpu_patch "%SRC%\src\dac.cpp" || exit /b 1
exit /b 0
:src_noggml
echo [zonos2] ERROR: %SRC%\ggml is empty and the submodule could not be fetched: remove %SRC% and run again
exit /b 1
:neon_patch
findstr /c:"#if defined(_MSC_VER) && !defined(__clang__)" "%~1" >nul && exit /b 0
powershell -NoProfile -c "$p='%~1';$s=[IO.File]::ReadAllText($p);$s=[regex]::Replace($s,'#ifdef _MSC_VER(\r?\n#define ggml_vld1q_u32)','#if defined(_MSC_VER) && !defined(__clang__)$1');[IO.File]::WriteAllText($p,$s)" || exit /b 1
exit /b 0
:igpu_patch
powershell -NoProfile -c "$p='%~1';$s=[IO.File]::ReadAllText($p);$s=[regex]::Replace($s,'(?m)^( *)if \(use_gpu\) dev = ggml_backend_dev_by_type\(GGML_BACKEND_DEVICE_TYPE_GPU\);\r?\n',{param($m) $m.Value+$m.Groups[1].Value+'if (use_gpu && !dev) dev = ggml_backend_dev_by_type(GGML_BACKEND_DEVICE_TYPE_IGPU);'+[char]10});$s=$s.Replace('m.is_gpu  = (ggml_backend_dev_type(dev) == GGML_BACKEND_DEVICE_TYPE_GPU);','m.is_gpu  = (ggml_backend_dev_type(dev) != GGML_BACKEND_DEVICE_TYPE_CPU);');[IO.File]::WriteAllText($p,$s)" || exit /b 1
exit /b 0
:build_one
set "T=%~1"
set "B=%SRC%\build-%T%"
set "D=%SRC%\zonos2-server-%T%"
set "CV="
echo === %T%
rem CPU and Vulkan: clang-cl, whose ggml CPU code is faster than MSVC's (and the only compiler ggml takes for ARM),
rem with the static C runtime, so the zip needs only system DLLs. CUDA: nvcc takes only MSVC's cl.exe as host compiler,
rem with the DLL runtime, which is bundled. The GPU builds keep their CPU part at SSE4.2 on x64, ARMv8.0 on arm64: the
rem GPU runs the model, and older CPUs stay in
set "COMMON=-G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DGGML_AVX512=OFF -DGGML_CCACHE=OFF"
set "STATIC=-DCMAKE_POLICY_DEFAULT_CMP0091=NEW -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded"
set "SSE42=-DGGML_SSE42=ON -DGGML_AVX=OFF -DGGML_AVX2=OFF -DGGML_FMA=OFF -DGGML_F16C=OFF -DGGML_BMI2=OFF"
rem clang-cl gets ggml's MSVC flag /arch:SSE4.2, which it ignores ("for 64-bit expected one of AVX, AVX2, AVX512"): the
rem SSE4.2 code would build for SSE2, without ggml's SSE3 to SSE4.2 paths. -msse4.2 in CMAKE_<LANG>_FLAGS_INIT, to
rem which CMake adds its /DWIN32 /D_WINDOWS /EHsc (CMAKE_<LANG>_FLAGS would replace them), on a build tree's first
rem configure. Not in CFLAGS, which would reach vulkan-shaders-gen, built with MSVC's cl; nor for CUDA, whose host
rem compiler is MSVC's cl too
set "SSE42CL=%SSE42% -DCMAKE_C_FLAGS_INIT=-msse4.2 -DCMAKE_CXX_FLAGS_INIT=-msse4.2"
set "AVX2=-DGGML_SSE42=ON -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DGGML_BMI2=ON"
set "ARMV80=-DGGML_CPU_ARM_ARCH=armv8-a"
set "ARMV82=-DGGML_CPU_ARM_ARCH=armv8.2-a+dotprod+fp16"
set "CLANG=-DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl %STATIC%"
if /i "%T%"=="windows-x64-cpu-avx2" set "FLAGS=%CLANG% %AVX2%"
if /i "%T%"=="windows-x64-cpu-sse42" set "FLAGS=%CLANG% %SSE42CL%"
if /i "%T%"=="windows-arm64-cpu" set "FLAGS=%CLANG% %ARMV80%"
if /i "%T%"=="windows-arm64-cpu-v82" set "FLAGS=%CLANG% %ARMV82%"
if /i "%T%"=="windows-x64-vulkan" (set "CPUF=%SSE42CL%" & goto :bo_vulkan)
if /i "%T%"=="windows-arm64-vulkan" (set "CPUF=%ARMV80%" & goto :bo_vulkan)
if /i "%T%"=="windows-x64-cuda12" (set "CV=%CUDA12%" & set "CA=%ARCHS12%" & goto :bo_cuda)
if /i "%T%"=="windows-x64-cuda13" (set "CV=%CUDA13%" & set "CA=%ARCHS13%" & goto :bo_cuda)
goto :bo_cmake
:bo_vulkan
call :ensure_sdk || exit /b 1
set "FLAGS=%CLANG% %CPUF% -DGGML_VULKAN=ON"
goto :bo_cmake
:bo_cuda
call :ensure_cuda %CV% || exit /b 1
set "CUDADIR=%TOOLS%\cuda-%CV%"
set "CUDAF=%CUDADIR:\=/%"
set "NVF="
if "%NVCC_ALLOW_UNSUPPORTED%"=="1" set "NVF=-DCMAKE_CUDA_FLAGS=-allow-unsupported-compiler"
set "FLAGS=-DCMAKE_C_COMPILER=cl -DCMAKE_CXX_COMPILER=cl %SSE42% -DGGML_CUDA=ON -DGGML_CUDA_NCCL=OFF "-DCMAKE_CUDA_COMPILER=%CUDAF%/bin/nvcc.exe" "-DCUDAToolkit_ROOT=%CUDAF%" "-DCMAKE_CUDA_ARCHITECTURES=%CA%" %NVF%"
set "PATH=%CUDADIR%\bin;%PATH%"
:bo_cmake
cmake -S "%SRC%" -B "%B%" %COMMON% %FLAGS%
if errorlevel 1 goto :bo_fail
cmake --build "%B%" --target zonos2-server -j %JOBS%
if errorlevel 1 goto :bo_fail
if exist "%D%" rmdir /s /q "%D%"
mkdir "%D%"
copy /y "%B%\zonos2-server.exe" "%D%\" >nul || exit /b 1
if defined CV call :bundle_cuda || exit /b 1
call :pack || exit /b 1
if "%CLEAN%"=="1" rmdir /s /q "%B%"
exit /b 0
:bo_fail
echo [zonos2] ERROR: %T% failed to build, see above
if defined CV echo [zonos2]   if nvcc rejects this Visual Studio version: set NVCC_ALLOW_UNSUPPORTED=1, or use the Visual Studio 2022 release CUDA %CV% supports
exit /b 1
:bundle_cuda
rem next to the exe, where Windows looks first: this toolkit's CUDA runtime and cuBLAS (CUDA 13 keeps them in
rem bin\x64, hence /r) and the VC++ runtime that nvcc's /MD build needs
for /r "%CUDADIR%\bin" %%f in (cudart64_*.dll cublas64_*.dll cublasLt64_*.dll) do copy /y "%%f" "%D%\" >nul
if not exist "%D%\cublasLt64_*.dll" goto :bc_nocublas
set "CRT="
for /d %%d in ("%VCToolsRedistDir%x64\Microsoft.VC*.CRT") do set "CRT=%%~fd"
if not defined CRT goto :bc_nocrt
copy /y "%CRT%\*.dll" "%D%\" >nul || exit /b 1
exit /b 0
:bc_nocublas
echo [zonos2] ERROR: no cublasLt64 DLL under %CUDADIR%\bin
exit /b 1
:bc_nocrt
echo [zonos2] ERROR: no VC++ runtime under %VCToolsRedistDir%x64
exit /b 1
:pack
xcopy /e /i /q /y "%SRC%\emotion_directions" "%D%\emotion_directions" >nul || exit /b 1
xcopy /e /i /q /y "%SRC%\web" "%D%\web" >nul || exit /b 1
copy /y "%SRC%\ggml\LICENSE" "%D%\LICENSE-ggml" >nul || exit /b 1
> "%D%\NOTICE" echo zonos2.cpp %TAG% (Zyphra), redistributed with authorization
>> "%D%\NOTICE" echo cpp-httplib: Copyright (c) 2024 Yuji Hirose, MIT License
>> "%D%\NOTICE" echo nlohmann/json 3.11.3: Copyright (c) 2013-2023 Niels Lohmann, MIT License
>> "%D%\NOTICE" echo ggml: MIT License, see LICENSE-ggml
if defined CV echo cudart64, cublas64, cublasLt64: NVIDIA CUDA runtime and cuBLAS %CV%, redistributed under the NVIDIA CUDA Toolkit EULA>> "%D%\NOTICE"
if defined CV echo msvcp140, vcruntime140, concrt140: Microsoft Visual C++ runtime, redistributed under the Visual Studio license terms>> "%D%\NOTICE"
if exist "%D%.zip" del /q "%D%.zip"
powershell -NoProfile -c "Compress-Archive -LiteralPath '%D%' -DestinationPath '%D%.zip' -CompressionLevel Optimal" || exit /b 1
echo --- %T% DLLs the exe loads:
dumpbin /nologo /dependents "%D%\zonos2-server.exe" | findstr /i /r "\.dll"
echo --- %T% zip SHA-256:
certutil -hashfile "%D%.zip" SHA256 | findstr /v /c:"hash" /c:"CertUtil"
exit /b 0
:ensure_sdk
call :find_sdk
if exist "%VULKAN_SDK%\Bin\glslc.exe" if exist "%VULKAN_SDK%\Lib\vulkan-1.lib" goto :es_ok
if not "%INSTALL%"=="1" goto :es_none
call :install_sdk || exit /b 1
:es_ok
set "PATH=%VULKAN_SDK%\Bin;%PATH%"
exit /b 0
:es_none
echo [zonos2] ERROR: no LunarG Vulkan SDK - install it, or drop --no-install
exit /b 1
:find_sdk
if defined VULKAN_SDK exit /b 0
for /f "delims=" %%d in ('dir /b /ad /o-n "%LOCALAPPDATA%\VulkanSDK" 2^>nul') do if not defined VULKAN_SDK set "VULKAN_SDK=%LOCALAPPDATA%\VulkanSDK\%%d"
if defined VULKAN_SDK exit /b 0
for /f "delims=" %%d in ('dir /b /ad /o-n "C:\VulkanSDK" 2^>nul') do if not defined VULKAN_SDK set "VULKAN_SDK=C:\VulkanSDK\%%d"
exit /b 0
:install_sdk
set "VKVER="
rem the SDK of this machine's architecture: LunarG's "windows" platform is x64, "warm" is arm64
for /f "usebackq delims=" %%v in (`curl.exe -fsSL https://vulkan.lunarg.com/sdk/latest/%VKPLAT%.txt`) do set "VKVER=%%v"
if not defined VKVER (echo [zonos2] ERROR: cannot reach vulkan.lunarg.com & exit /b 1)
set "VKEXE=%TEMP%\vulkan_sdk_%VKPLAT%_%VKVER%.exe"
echo [zonos2] installing the LunarG Vulkan SDK %VKVER% for %HOSTA% into %LOCALAPPDATA%\VulkanSDK\%VKVER%
curl.exe -fL -o "%VKEXE%" https://sdk.lunarg.com/sdk/download/%VKVER%/%VKPLAT%/vulkan_sdk.exe || exit /b 1
call :check_sha "%VKEXE%" https://sdk.lunarg.com/sdk/sha/%VKVER%/%VKPLAT%/vulkan_sdk.exe.txt || exit /b 1
"%VKEXE%" --root "%LOCALAPPDATA%\VulkanSDK\%VKVER%" --accept-licenses --default-answer --confirm-command install copy_only=1 || exit /b 1
del /q "%VKEXE%" 2>nul
set "VULKAN_SDK=%LOCALAPPDATA%\VulkanSDK\%VKVER%"
if not exist "%VULKAN_SDK%\Bin\glslc.exe" (echo [zonos2] ERROR: the SDK install did not produce Bin\glslc.exe & exit /b 1)
exit /b 0
:check_sha
set "SHAEXP="
for /f "usebackq tokens=1" %%s in (`curl.exe -fsSL %~2 2^>nul`) do if not defined SHAEXP set "SHAEXP=%%s"
if not defined SHAEXP goto :cs_none
set "SHAGOT="
for /f "usebackq delims=" %%h in (`powershell -NoProfile -c "(Get-FileHash -Algorithm SHA256 -LiteralPath '%~1').Hash"`) do set "SHAGOT=%%h"
if /i "%SHAEXP%"=="%SHAGOT%" exit /b 0
echo [zonos2] ERROR: checksum mismatch for %~nx1
exit /b 1
:cs_none
echo [zonos2] WARNING: no published checksum for %~nx1, skipping verification
exit /b 0
:ensure_cuda
rem CUDA %1 from NVIDIA's redistributable archives - redistrib_%1.json lists each component's zip and sha256: the
rem compiler (nvcc, plus crt and nvvm, separate since CUDA 13), the runtime, the CCCL headers and cuBLAS, merged into
rem one toolkit folder (CCCL is cuda_cccl up to CUDA 13.2, cccl from 13.3). No installer, no driver, no admin rights,
rem several CUDA releases side by side
set "CUDADIR=%TOOLS%\cuda-%~1"
if exist "%CUDADIR%\bin\nvcc.exe" exit /b 0
if not "%INSTALL%"=="1" goto :ec_none
echo [zonos2] downloading the CUDA %~1 compiler, runtime and cuBLAS into %CUDADIR%, about 3 GB
powershell -NoProfile -ExecutionPolicy Bypass -c "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';$v='%~1';$d='%CUDADIR%';$b='https://developer.download.nvidia.com/compute/cuda/redist/';$j=Invoke-RestMethod ($b+'redistrib_'+$v+'.json');New-Item -ItemType Directory -Force $d | Out-Null;foreach($c in @('cuda_nvcc','cuda_crt','libnvvm','cuda_cudart','cuda_cccl','cccl','libcublas')){$e=$j.$c.'windows-x86_64';if(-not $e){continue};$z=Join-Path $env:TEMP ([IO.Path]::GetFileName($e.relative_path));Write-Host ('[zonos2]   '+$c+' '+$j.$c.version);Invoke-WebRequest -UseBasicParsing ($b+$e.relative_path) -OutFile $z;if((Get-FileHash -Algorithm SHA256 $z).Hash -ne $e.sha256.ToUpper()){throw ('checksum mismatch: '+$c)};$t=Join-Path $env:TEMP ('zcuda'+[guid]::NewGuid().ToString('N'));Expand-Archive -LiteralPath $z -DestinationPath $t -Force;$r=(Get-ChildItem $t | Select-Object -First 1).FullName;robocopy $r $d /E /NFL /NDL /NJH /NJS /NP | Out-Null;if($LASTEXITCODE -ge 8){throw ('copy failed: '+$c)};Remove-Item $t -Recurse -Force;Remove-Item $z};exit 0" || exit /b 1
if not exist "%CUDADIR%\bin\nvcc.exe" goto :ec_nonvcc
exit /b 0
:ec_none
echo [zonos2] ERROR: no CUDA %~1 in %CUDADIR% - drop --no-install to download it
exit /b 1
:ec_nonvcc
echo [zonos2] ERROR: CUDA %~1 has no bin\nvcc.exe after the download - check that release on developer.download.nvidia.com/compute/cuda/redist
exit /b 1
:llvm_path
rem vcvarsall does not put Visual Studio's clang-cl on PATH: put the one of this machine (Llvm\x64 or Llvm\ARM64) first,
rem unless PATH has a clang-cl compiling for this machine already (an x64 one on arm64 would build x64 code)
call :clang_ok && exit /b 0
if defined VCINSTALLDIR if exist "%VCINSTALLDIR%Tools\Llvm\%LLVMDIR%\bin\clang-cl.exe" set "PATH=%VCINSTALLDIR%Tools\Llvm\%LLVMDIR%\bin;%PATH%"
exit /b 0
:clang_ok
rem the clang-cl on PATH compiles for this machine by default
clang-cl --version 2>nul | findstr /b /c:"Target: %TRIPLE%" >nul
exit /b %ERRORLEVEL%
:vs_env
rem already in a Visual Studio environment for this machine: keep it
if /i not "%VSCMD_ARG_TGT_ARCH%"=="%HOSTA%" goto :vs_find
where cl >nul 2>&1 && exit /b 0
:vs_find
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" exit /b 0
rem run vswhere outside any ( ) block: its path holds "(x86)", whose ")" would end a for /f clause early
set "VSPATH="
set "VSOUT=%TEMP%\zonos2_vspath_%RANDOM%.txt"
"%VSWHERE%" -latest -products * -requires %VSTOOLS% -property installationPath > "%VSOUT%" 2>nul
set /p VSPATH=<"%VSOUT%"
del /q "%VSOUT%" 2>nul
if not defined VSPATH exit /b 0
if not exist "%VSPATH%\VC\Auxiliary\Build\vcvarsall.bat" exit /b 0
echo [zonos2] loading the Visual Studio C++ environment for %HOSTA% from %VSPATH%
call "%VSPATH%\VC\Auxiliary\Build\vcvarsall.bat" %HOSTA% >nul
exit /b 0
:can_add_clang
rem clang-cl can be added: installing is allowed and this Visual Studio has its installer
if not "%INSTALL%"=="1" exit /b 1
if not defined VSPATH if defined VSINSTALLDIR set "VSPATH=%VSINSTALLDIR:~0,-1%"
if not defined VSPATH exit /b 1
if not exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\setup.exe" exit /b 1
exit /b 0
:ensure_clang
rem the CPU and Vulkan targets need clang-cl: add the C++ Clang tools to the Visual Studio found here, with its own
rem installer (it asks for admin rights through UAC), then pick clang-cl up from that Visual Studio
call :clang_ok && exit /b 0
call :can_add_clang || exit /b 0
echo [zonos2] adding clang-cl (C++ Clang tools for Windows) to the Visual Studio in %VSPATH% - accept the UAC prompt, then
echo [zonos2] the Visual Studio Installer works in the background for a few minutes
rem a quiet modify must run elevated from the start (setup.exe exits 5007 otherwise): start it elevated through
rem PowerShell and wait for it and the processes it starts (Start-Process -Wait; setup.exe has no --wait, only the
rem vs_buildtools bootstrapper does). 0 and 3010 (reboot advised, not needed for the compiler) are success
set "VSCOMPS=--add Microsoft.VisualStudio.Component.VC.Llvm.Clang --add Microsoft.VisualStudio.Component.VC.Llvm.ClangToolset"
call :vs_modify
call :llvm_path
call :clang_ok && exit /b 0
rem no ( ) block here: VSPATH holds "(x86)"
if not exist "%VSPATH%\VC\Tools\Llvm\%LLVMDIR%\bin\clang-cl.exe" goto :ec_noclang
set "PATH=%VSPATH%\VC\Tools\Llvm\%LLVMDIR%\bin;%PATH%"
exit /b 0
:ec_noclang
echo [zonos2] ERROR: clang-cl for %HOSTA% is still missing after the Visual Studio modify - was the UAC prompt declined? Add "C++ Clang Compiler for Windows" in the Visual Studio Installer (VC\Tools\Llvm\%LLVMDIR%), or on x64 build only the CUDA targets
exit /b 1
:vs_modify
rem adds the components in VSCOMPS to the Visual Studio in VSPATH, elevated (one UAC prompt)
powershell -NoProfile -c "$q=[char]34;try{$p=Start-Process -FilePath '%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\setup.exe' -ArgumentList ('modify --installPath '+$q+'%VSPATH%'+$q+' %VSCOMPS% --quiet --norestart') -Verb RunAs -Wait -PassThru}catch{Write-Host '[zonos2] the UAC prompt was declined';exit 1};if($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010){Write-Host ('[zonos2] the Visual Studio Installer exited with '+$p.ExitCode);exit 1};exit 0"
exit /b 0
:install_bt
where cl >nul 2>&1 && call :clang_ok && exit /b 0
set "VSCOMPS=--add Microsoft.VisualStudio.Workload.VCTools --add %VSTOOLS% --add Microsoft.VisualStudio.Component.VC.Llvm.Clang --add Microsoft.VisualStudio.Component.VC.Llvm.ClangToolset"
rem a Visual Studio already here (VSPATH, from vs_env): add the missing components to it with its own installer;
rem winget would only report the Build Tools as already installed
if not defined VSPATH if defined VSINSTALLDIR set "VSPATH=%VSINSTALLDIR:~0,-1%"
if not defined VSPATH goto :bt_winget
if not exist "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\setup.exe" goto :bt_winget
echo [zonos2] adding C++ and clang-cl to the Visual Studio in %VSPATH% - a UAC prompt may appear
call :vs_modify
goto :bt_check
:bt_winget
echo [zonos2] installing Visual Studio 2022 Build Tools with C++ and clang-cl - several GB, a UAC prompt may appear
winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --silent --accept-package-agreements --accept-source-agreements --override "--quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --add %VSTOOLS% --add Microsoft.VisualStudio.Component.VC.Llvm.Clang --add Microsoft.VisualStudio.Component.VC.Llvm.ClangToolset --includeRecommended"
:bt_check
call :vs_env
call :llvm_path
where cl >nul 2>&1 && call :clang_ok && exit /b 0
echo [zonos2] ERROR: the C++ build tools or clang-cl are still not usable - finish the Visual Studio install, then run this again
exit /b 1
