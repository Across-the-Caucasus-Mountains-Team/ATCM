@echo off
setlocal
cd /d "%~dp0"
if not exist "descriptor.mod" goto badfolder
if not exist "map\provinces.bmp" goto badfolder
if not exist "history\" goto badfolder
set "atcmBackup=%~dp0ATCM-Removed-Files-Backup"
for %%F in (
    "common\dynamic_modifiers\CHE_foreign_volunteers_dm.txt"
    "common\units\CHE_white_stockings.txt"
    "gfx\interface\divisions\CHE_vol\white_stockings_large.dds"
    "gfx\interface\divisions\CHE_vol\white_stockings_small.dds"
    "gfx\interface\portraits\CHE_vol\white_stockings_large.dds"
    "gfx\interface\portraits\CHE_vol\white_stockings_large.png"
    "gfx\interface\portraits\CHE_vol\white_stockings_small.dds"
    "gfx\interface\portraits\CHE_vol\white_stockings_small.png"
 ) do (
    if exist "%%~F" (
        for %%D in ("%atcmBackup%\%%~F") do if not exist "%%~dpD" mkdir "%%~dpD"
        copy /y "%%~F" "%atcmBackup%\%%~F" >nul
        if errorlevel 1 goto failed
        del /q "%%~F"
        if exist "%%~F" goto failed
    )
)
echo Obsolete files removed. Other files were not deleted.
echo Backup: "%atcmBackup%"
pause
exit /b 0
:badfolder
echo Copy this CMD file into the ATCM mod folder, beside descriptor.mod.
echo Then run it again from that folder.
pause
exit /b 1
:failed
echo A file could not be backed up or removed. Close HOI4 and check file access.
echo Files already backed up are in "%atcmBackup%".
pause
exit /b 1
