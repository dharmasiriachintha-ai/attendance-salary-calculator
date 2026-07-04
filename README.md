# Employee Attendance Salary System

Streamlit app for employee registration, attendance upload, salary calculation, and Excel/PDF salary report export.

## Streamlit Entry Point

```text
app.py
```

Use `app.py` as the main file when deploying on Streamlit Community Cloud.

## Features

- Register and edit employee profiles.
- Upload attendance files as Excel, CSV, or PDF.
- Auto-detect attendance table headers and map common columns.
- Review and edit extracted attendance data before salary generation.
- Calculate worked days, OT, Saturday OT, Sunday SOT, late hours, arrival allowance, EPF deduction, and net salary.
- Export final salary report as Excel and PDF.

## Supported Upload Formats

- `.csv`
- `.xlsx`
- `.xls`
- `.xlsm`
- `.xlsb`
- `.xlx`
- `.pdf`

Some attendance devices export HTML tables using a `.xls` extension. The app includes a fallback parser for those files.

## Deploy To Streamlit Community Cloud

1. Push this folder to a GitHub repository.
2. In Streamlit Community Cloud, create a new app from that repository.
3. Set the main file path to:

```text
app.py
```

The required Python version and package dependencies are included in `runtime.txt` and `requirements.txt`.

## Local Run

From the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_app.ps1
```

Or:

```powershell
.\run_app.bat
```

Then open:

```text
http://localhost:8501
```

## Runtime Data

Employee registration data is stored locally in:

```text
data/employees.json
```

That folder is ignored by Git because it can contain private employee information. The app creates it automatically when needed.

On Streamlit Community Cloud, local file storage can reset when the app restarts or redeploys. For permanent multi-user storage, connect an external database or cloud storage later.

## Optional PDF Fallback

PDF extraction uses `pdfplumber` by default. Camelot is optional and listed in:

```text
requirements-pdf-camelot.txt
```

Camelot can require system-level dependencies, so it is kept out of the default cloud deployment requirements.

