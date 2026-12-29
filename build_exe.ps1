$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

$IconPath = Join-Path $Root "assets\app.ico"

Write-Host "Building AutoAgentSender.exe using $Python ..."
& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "AutoAgentSender" `
    --icon "$IconPath" `
    --paths (Join-Path $Root "src") `
    --hidden-import "comtypes" `
    --hidden-import "comtypes.client" `
    --hidden-import "comtypes.stream" `
    --collect-submodules "comtypes" `
    --collect-all "uiautomation" `
    --exclude-module "comtypes.test" `
    --exclude-module "numpy" `
    --exclude-module "PIL" `
    --exclude-module "onnxruntime" `
    --exclude-module "faster_whisper" `
    --exclude-module "ctranslate2" `
    --exclude-module "av" `
    --exclude-module "openai" `
    --exclude-module "anthropic" `
    --exclude-module "selenium" `
    --exclude-module "appium" `
    --exclude-module "huggingface_hub" `
    --exclude-module "tokenizers" `
    --exclude-module "requests" `
    --exclude-module "httpx" `
    --exclude-module "yaml" `
    --exclude-module "tkinter" `
    --exclude-module "unittest" `
    --exclude-module "PyQt6.QtWebEngineCore" `
    --exclude-module "PyQt6.QtWebEngineWidgets" `
    --exclude-module "PyQt6.QtMultimedia" `
    --exclude-module "PyQt6.QtMultimediaWidgets" `
    --exclude-module "PyQt6.QtQuick" `
    --exclude-module "PyQt6.QtQml" `
    --exclude-module "PyQt6.QtBluetooth" `
    --exclude-module "PyQt6.QtNfc" `
    --exclude-module "PyQt6.QtPositioning" `
    --exclude-module "PyQt6.QtRemoteObjects" `
    --exclude-module "PyQt6.QtSensors" `
    --exclude-module "PyQt6.QtSerialPort" `
    --exclude-module "PyQt6.QtSql" `
    --exclude-module "PyQt6.QtNetwork" `
    --exclude-module "PyQt6.QtOpenGL" `
    --exclude-module "PyQt6.QtOpenGLWidgets" `
    --exclude-module "PyQt6.QtPdf" `
    --exclude-module "PyQt6.QtPdfWidgets" `
    --exclude-module "PyQt6.QtSvg" `
    --exclude-module "PyQt6.QtSvgWidgets" `
    --exclude-module "PyQt6.QtTest" `
    --exclude-module "PyQt6.QtXml" `
    --exclude-module "PyQt6.QtDBus" `
    --exclude-module "PyQt6.QtDesigner" `
    --exclude-module "PyQt6.QtHelp" `
    --exclude-module "PyQt6.QtPrintSupport" `
    (Join-Path $Root "run.py")

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

$ExePath = Join-Path $Root "dist\AutoAgentSender.exe"
if (Test-Path $ExePath) {
    $SizeMB = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
    Write-Host "Build succeeded: $ExePath ($SizeMB MB)"
} else {
    throw "Expected output not found: $ExePath"
}
