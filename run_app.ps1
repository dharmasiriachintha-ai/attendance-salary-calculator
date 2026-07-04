$ErrorActionPreference = "Stop"

Set-Location -LiteralPath $PSScriptRoot

function Test-PythonCandidate {
    param(
        [string]$Exe,
        [string[]]$PrefixArgs = @()
    )

    try {
        $output = & $Exe @PrefixArgs -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $output) {
            return @{
                Exe = $Exe
                PrefixArgs = $PrefixArgs
                Display = $output[-1]
            }
        }
    }
    catch {
        return $null
    }

    return $null
}

function Find-Python {
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        $candidate = Test-PythonCandidate -Exe $pythonCommand.Source
        if ($candidate) {
            return $candidate
        }
    }

    $pyCommand = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($pyCommand) {
        $candidate = Test-PythonCandidate -Exe $pyCommand.Source -PrefixArgs @("-3")
        if ($candidate) {
            return $candidate
        }
    }

    $codexPython = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
    if (Test-Path -LiteralPath $codexPython) {
        $candidate = Test-PythonCandidate -Exe $codexPython
        if ($candidate) {
            return $candidate
        }
    }

    throw "Python was not found. Install Python from https://www.python.org/downloads/ and tick 'Add python.exe to PATH', then run this script again."
}

$python = Find-Python
Write-Host "Using Python: $($python.Display)"

if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..."
    & $python.Exe @($python.PrefixArgs + @("-m", "venv", ".venv"))
}

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

Write-Host "Installing app dependencies..."
& $venvPython -m pip install --upgrade pip
& $venvPython -m pip install -r requirements.txt

Write-Host ""
Write-Host "Starting Streamlit..."
Write-Host "Open this URL if the browser does not open automatically: http://localhost:8501"
& $venvPython -m streamlit run app.py
