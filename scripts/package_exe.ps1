param(
    [switch]$Clean
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PyInstaller = Join-Path $ProjectRoot ".venv\Scripts\pyinstaller.exe"
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$IconPath = Join-Path $ProjectRoot "assets\app_icon.ico"
$MetaDataPath = Join-Path $ProjectRoot "metaData"
$MainPath = Join-Path $ProjectRoot "main.py"

Set-Location $ProjectRoot

if (-not (Test-Path -LiteralPath $PyInstaller)) {
    throw "PyInstaller not found: $PyInstaller"
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Project Python not found: $Python"
}

if (-not (Test-Path -LiteralPath $IconPath)) {
    throw "Icon not found: $IconPath"
}

if (-not (Test-Path -LiteralPath $MetaDataPath)) {
    throw "metaData folder not found: $MetaDataPath"
}

if (-not (Test-Path -LiteralPath $MainPath)) {
    throw "main.py not found: $MainPath"
}

Write-Host "Checking spaCy and en_core_web_sm in the project environment..."
$NlpCheck = @'
import sys
try:
    import spacy
    from importlib.metadata import version
    model_version = version("en_core_web_sm")
    nlp = spacy.load("en_core_web_sm", disable=["ner"])
    doc = nlp("She would have been working.")
    if not all(doc.has_annotation(name) for name in ("TAG", "DEP", "LEMMA")):
        raise RuntimeError("English pipeline is missing tag, dependency or lemma annotations")
    print(f"NLP check OK: spaCy {spacy.__version__}, en_core_web_sm {model_version}")
except Exception as exc:
    print(f"NLP check failed: {exc}", file=sys.stderr)
    print("Use this project's Python to install dependencies and run: "
          "python -m spacy download en_core_web_sm", file=sys.stderr)
    sys.exit(1)
'@
$NlpCheck | & $Python -B -
if ($LASTEXITCODE -ne 0) {
    throw "spaCy/model preflight failed. Packaging was not started."
}

if ($Clean) {
    $CleanupRoot = [System.IO.Path]::GetFullPath($ProjectRoot).TrimEnd('\', '/')
    foreach ($Name in @("build", "dist", "PDFNoteReader.spec")) {
        $CleanupTarget = [System.IO.Path]::GetFullPath((Join-Path $CleanupRoot $Name))
        if ([System.IO.Path]::GetDirectoryName($CleanupTarget) -ne $CleanupRoot) {
            throw "Refusing to clean outside the project: $CleanupTarget"
        }
        if (Test-Path -LiteralPath $CleanupTarget) {
            Remove-Item -LiteralPath $CleanupTarget -Recurse -Force
        }
    }
}

& $PyInstaller `
    --windowed `
    --name PDFNoteReader `
    --icon "assets\app_icon.ico" `
    --add-data "metaData;metaData" `
    --add-data "assets\app_icon.ico;assets" `
    --collect-all en_core_web_sm `
    --copy-metadata en_core_web_sm `
    --copy-metadata spacy `
    main.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE."
}

Write-Host "Package ready: $(Join-Path $ProjectRoot 'dist\PDFNoteReader')"
Write-Host "Distribute the entire PDFNoteReader folder, including _internal."
