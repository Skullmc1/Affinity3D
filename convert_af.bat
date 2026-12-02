@echo off
if "%~1"=="" (
    echo Drag and drop one or more Affinity .af files onto this script
    echo to convert embedded 3D models to Blender (.blend), FBX, and OBJ.
    echo.
    pause
    exit /b 1
)
python "%~dp0af_to_blender.py" %*
echo.
pause
