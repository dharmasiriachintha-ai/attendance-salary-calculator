import datetime as dt
import html
import io
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components


st.set_page_config(
    page_title="Employee Attendance Salary System",
    layout="wide",
)

st.markdown(
    """
    <style>
    section[data-testid="stSidebar"] {
        background: #20232d;
        border-right: 1px solid #343846;
    }

    section[data-testid="stSidebar"] h1,
    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3 {
        font-size: 22px !important;
        line-height: 1.2 !important;
        margin-bottom: 14px !important;
    }

    section[data-testid="stSidebar"] label,
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] span {
        font-size: 16px !important;
    }

    section[data-testid="stSidebar"] .stRadio label {
        min-height: 34px;
        padding: 3px 0;
    }

    section[data-testid="stSidebar"] [data-testid="stMetricLabel"] {
        font-size: 15px !important;
        color: #f3f4f6 !important;
    }

    section[data-testid="stSidebar"] [data-testid="stMetricValue"] {
        font-size: 34px !important;
        font-weight: 700 !important;
    }

    section[data-testid="stSidebar"] [data-testid="stAlert"] {
        border-radius: 8px;
        border: 1px solid #355780;
    }

    .stButton > button,
    .stDownloadButton > button,
    div[data-testid="stFormSubmitButton"] button {
        border-radius: 8px !important;
        font-weight: 700 !important;
        min-height: 42px;
    }

    div[data-testid="stMetric"] {
        padding: 10px 12px;
        border: 1px solid #303746;
        border-radius: 8px;
        background: rgba(255, 255, 255, 0.02);
    }
    </style>
    """,
    unsafe_allow_html=True,
)


APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
EMPLOYEE_STORE = DATA_DIR / "employees.json"

REQUIRED_COLUMNS = ["Status", "OT", "Late"]
OPTIONAL_COLUMNS = ["Employee Name", "Month", "Date", "Check-in", "Check-out", "Worked Hours"]
STANDARD_COLUMNS = OPTIONAL_COLUMNS + REQUIRED_COLUMNS
MAPPING_NONE = "-- Not mapped --"


def ensure_data_store() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    if not EMPLOYEE_STORE.exists():
        EMPLOYEE_STORE.write_text("[]", encoding="utf-8")


def load_employees() -> List[Dict[str, object]]:
    ensure_data_store()
    try:
        return json.loads(EMPLOYEE_STORE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


def save_employees(employees: List[Dict[str, object]]) -> None:
    ensure_data_store()
    EMPLOYEE_STORE.write_text(
        json.dumps(employees, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def next_employee_id(employees: List[Dict[str, object]]) -> str:
    max_number = 0
    for employee in employees:
        match = re.search(r"(\d+)$", str(employee.get("employee_id", "")))
        if match:
            max_number = max(max_number, int(match.group(1)))
    return f"EMP{max_number + 1:04d}"


def find_employee(employees: List[Dict[str, object]], employee_id: str) -> Dict[str, object]:
    for employee in employees:
        if employee.get("employee_id") == employee_id:
            return employee
    return {}


def update_employee(employees: List[Dict[str, object]], updated_employee: Dict[str, object]) -> None:
    for index, employee in enumerate(employees):
        if employee.get("employee_id") == updated_employee.get("employee_id"):
            employees[index] = updated_employee
            save_employees(employees)
            return


def money(value: float) -> str:
    return f"{value:,.2f}"


def clean_header(value: object, fallback_index: int) -> str:
    text = "" if value is None else str(value).strip()
    text = re.sub(r"\s+", " ", text)
    return text or f"Column {fallback_index + 1}"


def make_unique_columns(columns: List[object]) -> List[str]:
    seen: Dict[str, int] = {}
    unique_columns: List[str] = []

    for index, column in enumerate(columns):
        base_name = clean_header(column, index)
        count = seen.get(base_name, 0)
        unique_name = base_name if count == 0 else f"{base_name} ({count + 1})"
        seen[base_name] = count + 1
        unique_columns.append(unique_name)

    return unique_columns


def normalize_column_name(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def clean_table_edges(df: pd.DataFrame) -> pd.DataFrame:
    cleaned = df.copy()
    cleaned = cleaned.dropna(how="all")
    cleaned = cleaned.dropna(axis=1, how="all")
    cleaned = cleaned.replace(r"^\s*$", pd.NA, regex=True)
    cleaned = cleaned.dropna(how="all")
    cleaned = cleaned.dropna(axis=1, how="all")
    return cleaned.reset_index(drop=True)


def attendance_table_score(df: pd.DataFrame) -> int:
    if len(df.columns) == 0:
        return 0

    mapping = guess_mapping(df)
    required_hits = sum(mapping.get(column, MAPPING_NONE) != MAPPING_NONE for column in REQUIRED_COLUMNS)
    optional_hits = sum(mapping.get(column, MAPPING_NONE) != MAPPING_NONE for column in OPTIONAL_COLUMNS)
    row_score = min(len(df), 40)
    return required_hits * 100 + optional_hits * 20 + row_score


def promote_detected_header(raw_df: pd.DataFrame) -> Tuple[pd.DataFrame, str]:
    raw_df = clean_table_edges(raw_df)
    if raw_df.empty:
        return pd.DataFrame(), ""

    best_index = None
    best_score = 0
    max_header_scan = min(len(raw_df), 30)

    for row_index in range(max_header_scan):
        row_values = raw_df.iloc[row_index].tolist()
        non_empty_values = [value for value in row_values if str(value).strip() and not pd.isna(value)]
        if len(non_empty_values) < 3:
            continue

        candidate_columns = make_unique_columns(row_values)
        candidate_df = pd.DataFrame(columns=candidate_columns)
        candidate_score = attendance_table_score(candidate_df)
        if candidate_score > best_score:
            best_score = candidate_score
            best_index = row_index

    if best_index is None or best_score < 240:
        fallback = raw_df.copy()
        fallback.columns = make_unique_columns(fallback.columns.tolist())
        return fallback, ""

    promoted = raw_df.iloc[best_index + 1 :].copy()
    promoted.columns = make_unique_columns(raw_df.iloc[best_index].tolist())
    promoted = clean_table_edges(promoted)
    message = f"Detected attendance header on row {best_index + 1}."
    return promoted, message


def read_excel_attendance(uploaded_file) -> Tuple[pd.DataFrame, str, List[str]]:
    file_bytes = uploaded_file.getvalue()
    warnings: List[str] = []

    try:
        workbook = pd.ExcelFile(io.BytesIO(file_bytes))
    except Exception as exc:
        html_df, html_warnings = read_html_excel_attendance(file_bytes)
        if not html_df.empty:
            return html_df, "Excel HTML table", html_warnings
        raise ValueError(
            "Could not read this Excel file. Save it again as .xlsx from Excel, then upload it. "
            f"Original error: {exc}"
        ) from exc

    candidates: List[Tuple[int, str, pd.DataFrame, str]] = []
    for sheet_name in workbook.sheet_names:
        try:
            raw_df = pd.read_excel(io.BytesIO(file_bytes), sheet_name=sheet_name, header=None)
        except Exception as exc:
            warnings.append(f"Skipped sheet '{sheet_name}' because it could not be read: {exc}")
            continue

        prepared_df, header_message = promote_detected_header(raw_df)
        candidates.append((attendance_table_score(prepared_df), sheet_name, prepared_df, header_message))

        try:
            default_df = pd.read_excel(io.BytesIO(file_bytes), sheet_name=sheet_name)
            default_df.columns = make_unique_columns(default_df.columns.tolist())
            default_df = clean_table_edges(default_df)
            candidates.append((attendance_table_score(default_df), sheet_name, default_df, ""))
        except Exception:
            pass

    if not candidates:
        raise ValueError("Could not read any sheets from this Excel workbook.")

    best_score, best_sheet, best_df, header_message = max(candidates, key=lambda candidate: candidate[0])
    if header_message:
        warnings.append(header_message)
    if len(workbook.sheet_names) > 1:
        warnings.append(f"Using Excel sheet '{best_sheet}' for attendance data.")
    if best_score < 300:
        warnings.append(
            "Excel columns could not be confidently detected. Please review the preview and column mapping."
        )

    return best_df, f"Excel sheet '{best_sheet}'", warnings


def read_html_excel_attendance(file_bytes: bytes) -> Tuple[pd.DataFrame, List[str]]:
    preview = file_bytes[:512].lower()
    if b"<html" not in preview and b"<table" not in preview:
        return pd.DataFrame(), []

    from html.parser import HTMLParser

    class TableParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.tables: List[List[List[str]]] = []
            self._table_stack: List[List[List[str]]] = []
            self._in_cell = False
            self._row: List[str] = []
            self._cell_parts: List[str] = []

        def handle_starttag(self, tag: str, attrs) -> None:
            tag = tag.lower()
            if tag == "table":
                self._table_stack.append([])
            elif tag == "tr" and self._table_stack:
                self._row = []
            elif tag in {"td", "th"} and self._table_stack:
                self._in_cell = True
                self._cell_parts = []

        def handle_data(self, data: str) -> None:
            if self._in_cell:
                self._cell_parts.append(data)

        def handle_endtag(self, tag: str) -> None:
            tag = tag.lower()
            if tag in {"td", "th"} and self._in_cell:
                text = re.sub(r"\s+", " ", "".join(self._cell_parts)).strip()
                self._row.append(text)
                self._in_cell = False
                self._cell_parts = []
            elif tag == "tr" and self._table_stack:
                if any(str(cell).strip() for cell in self._row):
                    self._table_stack[-1].append(self._row)
                self._row = []
            elif tag == "table" and self._table_stack:
                table = self._table_stack.pop()
                if table:
                    self.tables.append(table)

    try:
        text = file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = file_bytes.decode("latin1", errors="replace")

    parser = TableParser()
    parser.feed(text)

    candidates: List[Tuple[int, pd.DataFrame, str]] = []
    wide_rows: List[List[str]] = []
    for table in parser.tables:
        max_columns = max((len(row) for row in table), default=0)
        if max_columns >= 3:
            wide_rows.extend(table)

    if wide_rows:
        max_columns = max(len(row) for row in wide_rows)
        padded_rows = [row + [""] * (max_columns - len(row)) for row in wide_rows]
        raw_df = pd.DataFrame(padded_rows)
        prepared_df, header_message = promote_detected_header(raw_df)
        candidates.append(
            (
                attendance_table_score(prepared_df),
                prepared_df,
                header_message or "Parsed combined HTML attendance tables.",
            )
        )

    for table_index, table in enumerate(parser.tables, start=1):
        if len(table) < 2:
            continue
        max_columns = max(len(row) for row in table)
        padded_rows = [row + [""] * (max_columns - len(row)) for row in table]
        raw_df = pd.DataFrame(padded_rows)
        prepared_df, header_message = promote_detected_header(raw_df)
        candidates.append((attendance_table_score(prepared_df), prepared_df, header_message or f"Parsed HTML table {table_index}."))

    if not candidates:
        return pd.DataFrame(), ["This .xls file looks like HTML, but no usable table was found."]

    best_score, best_df, header_message = max(candidates, key=lambda candidate: candidate[0])
    warnings = ["This .xls file is an HTML export, so it was parsed as an attendance table."]
    if header_message:
        warnings.append(header_message)
    if best_score < 300:
        warnings.append("HTML Excel columns could not be confidently detected. Please review the column mapping.")
    return best_df, warnings


def read_csv_attendance(uploaded_file) -> Tuple[pd.DataFrame, str, List[str]]:
    file_bytes = uploaded_file.getvalue()
    warnings: List[str] = []
    candidates: List[Tuple[int, pd.DataFrame, str]] = []

    for header in (None, 0):
        try:
            raw_df = pd.read_csv(io.BytesIO(file_bytes), header=header)
        except UnicodeDecodeError:
            raw_df = pd.read_csv(io.BytesIO(file_bytes), header=header, encoding="latin1")
        except Exception:
            continue

        if header is None:
            prepared_df, header_message = promote_detected_header(raw_df)
        else:
            raw_df.columns = make_unique_columns(raw_df.columns.tolist())
            prepared_df = clean_table_edges(raw_df)
            header_message = ""
        candidates.append((attendance_table_score(prepared_df), prepared_df, header_message))

    if not candidates:
        raise ValueError("Could not read this CSV file.")

    best_score, best_df, header_message = max(candidates, key=lambda candidate: candidate[0])
    if header_message:
        warnings.append(header_message)
    if best_score < 300:
        warnings.append("CSV columns could not be confidently detected. Please review the preview and column mapping.")
    return best_df, "CSV", warnings


def load_tabular_file(uploaded_file) -> Tuple[pd.DataFrame, str, List[str]]:
    suffix = uploaded_file.name.rsplit(".", 1)[-1].lower()

    if suffix == "csv":
        return read_csv_attendance(uploaded_file)

    if suffix in {"xls", "xlsx", "xlsm", "xlsb", "xlx"}:
        return read_excel_attendance(uploaded_file)

    if suffix == "pdf":
        return extract_pdf_tables(uploaded_file)

    raise ValueError("Unsupported file type. Upload CSV, Excel (.xlsx/.xls), or PDF.")


def extract_pdf_tables(uploaded_file) -> Tuple[pd.DataFrame, str, List[str]]:
    file_bytes = uploaded_file.getvalue()
    warnings: List[str] = []

    pdfplumber_df = extract_with_pdfplumber(file_bytes)
    if not pdfplumber_df.empty:
        warnings.extend(pdf_quality_warnings(pdfplumber_df))
        return pdfplumber_df, "PDF via pdfplumber", warnings

    warnings.append("pdfplumber could not find a usable table. Trying Camelot fallback.")
    camelot_df, camelot_warning = extract_with_camelot(file_bytes)
    if camelot_warning:
        warnings.append(camelot_warning)
    if not camelot_df.empty:
        warnings.extend(pdf_quality_warnings(camelot_df))
        return camelot_df, "PDF via Camelot", warnings

    raise ValueError(
        "Could not extract an attendance table from this PDF. Try Excel/CSV, or use a PDF with clear table borders/text."
    )


def extract_with_pdfplumber(file_bytes: bytes) -> pd.DataFrame:
    try:
        import pdfplumber
    except ImportError:
        return pd.DataFrame()

    tables: List[pd.DataFrame] = []
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables() or []:
                cleaned_rows = [
                    ["" if cell is None else str(cell).strip() for cell in row]
                    for row in table
                    if any(cell is not None and str(cell).strip() for cell in row)
                ]
                if len(cleaned_rows) < 2:
                    continue

                columns = make_unique_columns(cleaned_rows[0])
                tables.append(pd.DataFrame(cleaned_rows[1:], columns=columns))

    return combine_tables(tables)


def extract_with_camelot(file_bytes: bytes) -> Tuple[pd.DataFrame, str]:
    try:
        import camelot
    except ImportError:
        return pd.DataFrame(), "Camelot fallback is not installed. Install requirements-pdf-camelot.txt if you need it."

    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as temp_file:
            temp_file.write(file_bytes)
            temp_path = temp_file.name

        tables = camelot.read_pdf(temp_path, pages="all", flavor="lattice")
        if len(tables) == 0:
            tables = camelot.read_pdf(temp_path, pages="all", flavor="stream")

        dataframes: List[pd.DataFrame] = []
        for table in tables:
            df = table.df.copy()
            if df.shape[0] < 2:
                continue

            df.columns = make_unique_columns(df.iloc[0].tolist())
            dataframes.append(df.iloc[1:].reset_index(drop=True))

        return combine_tables(dataframes), ""
    except Exception as exc:
        return pd.DataFrame(), f"Camelot fallback failed: {exc}"
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


def combine_tables(tables: List[pd.DataFrame]) -> pd.DataFrame:
    usable_tables = [table for table in tables if not table.empty]
    if not usable_tables:
        return pd.DataFrame()

    first_columns = usable_tables[0].columns.tolist()
    aligned_tables: List[pd.DataFrame] = []

    for table in usable_tables:
        table = table.copy()
        if len(table.columns) == len(first_columns):
            table.columns = first_columns
        aligned_tables.append(table)

    return pd.concat(aligned_tables, ignore_index=True)


def pdf_quality_warnings(df: pd.DataFrame) -> List[str]:
    warnings: List[str] = []
    if df.shape[0] < 2 or df.shape[1] < 3:
        warnings.append("The PDF table has very few rows or columns. Please review the preview carefully.")

    empty_ratio = df.replace("", pd.NA).isna().sum().sum() / max(df.size, 1)
    if empty_ratio > 0.35:
        warnings.append("The extracted PDF table contains many blank cells. Some values may be misaligned.")

    one_cell_rows = 0
    for _, row in df.iterrows():
        non_empty = [value for value in row.tolist() if str(value).strip()]
        if len(non_empty) <= 1:
            one_cell_rows += 1
    if one_cell_rows / max(len(df), 1) > 0.25:
        warnings.append("Several PDF rows appear collapsed into a single cell.")

    return warnings


def guess_mapping(df: pd.DataFrame) -> Dict[str, str]:
    normalized_lookup = {column: normalize_column_name(column) for column in df.columns}
    mapping = {target: MAPPING_NONE for target in STANDARD_COLUMNS}

    patterns = {
        "Employee Name": [r"^employee name$", r"^employee$", r"^staff name$", r"^name$", r"worker"],
        "Month": [r"^month$", r"salary month", r"pay month"],
        "Date": [r"^date$", r"attendance date", r"work date", r"^day$"],
        "Check-in": [
            r"^check in$",
            r"^checkin$",
            r"^in$",
            r"in time",
            r"time in",
            r"clock in",
            r"punch in",
            r"sign in",
        ],
        "Check-out": [
            r"^check out$",
            r"^checkout$",
            r"^out$",
            r"out time",
            r"time out",
            r"clock out",
            r"punch out",
            r"sign out",
        ],
        "Worked Hours": [
            r"^worked hours$",
            r"^worked$",
            r"^work$",
            r"^work hours$",
            r"^hours$",
            r"^attended$",
            r"attended hours",
            r"duty hours",
            r"total hours",
            r"working hours",
        ],
        "Status": [r"^status$", r"attendance status", r"work status", r"daily status"],
        "OT": [r"^ot$", r"^o t$", r"^ot1$", r"overtime", r"ot hours", r"extra hours"],
        "Late": [r"^late$", r"late hours", r"lateness", r"delay", r"late time"],
    }

    for target, target_patterns in patterns.items():
        for column, normalized in normalized_lookup.items():
            if any(re.search(pattern, normalized) for pattern in target_patterns):
                mapping[target] = column
                break

    return mapping


def render_column_mapping(df: pd.DataFrame, detected_mapping: Dict[str, str], key_prefix: str) -> Dict[str, str]:
    options = [MAPPING_NONE] + df.columns.tolist()
    mapping: Dict[str, str] = {}

    for row_start in range(0, len(STANDARD_COLUMNS), 4):
        row_targets = STANDARD_COLUMNS[row_start : row_start + 4]
        columns = st.columns(len(row_targets))
        for index, target in enumerate(row_targets):
            default_value = detected_mapping.get(target, MAPPING_NONE)
            default_index = options.index(default_value) if default_value in options else 0
            with columns[index]:
                mapping[target] = st.selectbox(
                    target,
                    options,
                    index=default_index,
                    key=f"{key_prefix}_mapping_{target}",
                    help=f"Select the source column for {target}.",
                )

    return mapping


def apply_mapping(df: pd.DataFrame, mapping: Dict[str, str]) -> pd.DataFrame:
    mapped_df = df.copy()
    for target, source in mapping.items():
        if source != MAPPING_NONE:
            mapped_df[target] = mapped_df[source]

    ordered_columns = [column for column in STANDARD_COLUMNS if column in mapped_df.columns]
    ordered_columns.extend([column for column in mapped_df.columns if column not in ordered_columns])
    return mapped_df[ordered_columns]


def missing_required_columns(mapping: Dict[str, str]) -> List[str]:
    return [column for column in REQUIRED_COLUMNS if mapping.get(column, MAPPING_NONE) == MAPPING_NONE]


def to_decimal_hours(value: object) -> float:
    if value is None or pd.isna(value):
        return 0.0

    if isinstance(value, pd.Timedelta):
        return value.total_seconds() / 3600

    if isinstance(value, dt.datetime):
        return value.hour + value.minute / 60 + value.second / 3600

    if isinstance(value, dt.time):
        return value.hour + value.minute / 60 + value.second / 3600

    if isinstance(value, (int, float)):
        number = float(value)
        return 0.0 if pd.isna(number) else number

    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null", "-"}:
        return 0.0

    text = text.replace("：", ":")
    text = re.sub(r"\s+", "", text)

    if ":" in text:
        sign = -1 if text.startswith("-") else 1
        text = text.lstrip("+-")
        parts = text.split(":")
        try:
            hours = float(parts[0]) if parts[0] else 0.0
            minutes = float(parts[1]) if len(parts) > 1 and parts[1] else 0.0
            seconds = float(parts[2]) if len(parts) > 2 and parts[2] else 0.0
        except ValueError:
            return 0.0

        return sign * (hours + minutes / 60 + seconds / 3600)

    try:
        return float(text.replace(",", ""))
    except ValueError:
        return 0.0


def parse_attendance_date(value: object) -> dt.date | None:
    if value is None or pd.isna(value):
        return None

    if isinstance(value, dt.datetime):
        return value.date()

    if isinstance(value, dt.date):
        return value

    if isinstance(value, (int, float)):
        number = float(value)
        if 20000 <= number <= 60000:
            try:
                return (dt.date(1899, 12, 30) + dt.timedelta(days=int(number))).date()
            except AttributeError:
                return dt.date(1899, 12, 30) + dt.timedelta(days=int(number))

    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null", "-"}:
        return None

    if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}$", text):
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=False)
    elif re.match(r"^\d{1,2}[-/]\d{1,2}[-/]\d{4}$", text):
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=True)
    else:
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=True)

    if pd.isna(parsed):
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=False)

    if pd.isna(parsed):
        return None

    return parsed.date()


def worked_hours_for_special_day(row: pd.Series) -> float:
    for alias in ["Worked Hours", "Work", "Work Hours", "Hours", "Duty Hours", "Total Hours"]:
        column = get_column_by_alias(row, [alias])
        if column:
            worked_hours = to_decimal_hours(row.get(column))
            if worked_hours > 0:
                return worked_hours

    return to_decimal_hours(row.get("OT"))


def is_punch_value(value: object) -> bool:
    if value is None or pd.isna(value):
        return False

    text = str(value).strip()
    return text not in {"", "-", "0", "0:0", "0:00", "00:00", "nan", "None"}


def get_column_by_alias(df_or_row: object, aliases: List[str]) -> str | None:
    columns = df_or_row.index if isinstance(df_or_row, pd.Series) else df_or_row.columns
    normalized_aliases = {normalize_column_name(alias) for alias in aliases}

    for column in columns:
        normalized = normalize_column_name(column)
        if normalized in normalized_aliases:
            return str(column)

    return None


def has_attendance_punch(row: pd.Series) -> bool:
    check_in_column = get_column_by_alias(row, ["Check-in", "Check In", "In", "Time In"])
    check_out_column = get_column_by_alias(row, ["Check-out", "Check Out", "Out", "Time Out"])

    return (
        bool(check_in_column and is_punch_value(row.get(check_in_column)))
        or bool(check_out_column and is_punch_value(row.get(check_out_column)))
    )


def has_complete_attendance_punch(row: pd.Series) -> bool:
    check_in_column = get_column_by_alias(row, ["Check-in", "Check In", "In", "Time In"])
    check_out_column = get_column_by_alias(row, ["Check-out", "Check Out", "Out", "Time Out"])

    return (
        bool(check_in_column and is_punch_value(row.get(check_in_column)))
        and bool(check_out_column and is_punch_value(row.get(check_out_column)))
    )


def get_check_time(row: pd.Series, direction: str) -> dt.time | None:
    aliases = (
        ["Check-in", "Check In", "In", "Time In", "Clock In"]
        if direction == "in"
        else ["Check-out", "Check Out", "Out", "Time Out", "Clock Out"]
    )
    column = get_column_by_alias(row, aliases)
    if not column or not is_punch_value(row.get(column)):
        return None

    value = row.get(column)
    if isinstance(value, dt.datetime):
        return value.time()
    if isinstance(value, dt.time):
        return value

    text = str(value).strip()
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%I:%M %p"):
        try:
            return dt.datetime.strptime(text, fmt).time()
        except ValueError:
            continue

    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.time()


def clock_duration_hours(start_time: dt.time | None, end_time: dt.time | None) -> float:
    if not start_time or not end_time:
        return 0.0

    base_date = dt.date(2000, 1, 1)
    start_dt = dt.datetime.combine(base_date, start_time)
    end_dt = dt.datetime.combine(base_date, end_time)
    if end_dt < start_dt:
        end_dt += dt.timedelta(days=1)

    return max((end_dt - start_dt).total_seconds() / 3600, 0)


def row_worked_duration(row: pd.Series) -> float:
    worked_hours = worked_hours_for_special_day(row)
    if worked_hours > 0:
        return worked_hours

    return clock_duration_hours(get_check_time(row, "in"), get_check_time(row, "out"))


def sunday_worked_hours_for_row(row: pd.Series) -> float:
    if has_complete_attendance_punch(row):
        return clock_duration_hours(get_check_time(row, "in"), get_check_time(row, "out"))

    return row_worked_duration(row)


def row_is_worked(row: pd.Series) -> bool:
    status = str(row.get("Status", "")).strip()
    return bool(re.search("W", status, flags=re.IGNORECASE)) or has_attendance_punch(row)


def row_date(row: pd.Series) -> dt.date | None:
    return parse_attendance_date(row.get("Date")) if "Date" in row.index else None


def row_is_sunday(row: pd.Series) -> bool:
    attendance_date = row_date(row)
    return bool(attendance_date and attendance_date.weekday() == 6)


def row_is_saturday(row: pd.Series) -> bool:
    attendance_date = row_date(row)
    return bool(attendance_date and attendance_date.weekday() == 5)


def worked_day_summary(
    attendance_df: pd.DataFrame,
    excluded_dates: set[dt.date] | None = None,
) -> Tuple[int, List[Dict[str, object]]]:
    excluded_dates = excluded_dates or set()
    worked_rows = 0
    punch_only_rows: List[Dict[str, object]] = []

    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if attendance_date in excluded_dates or row_is_sunday(row):
            continue

        status_has_w = bool(re.search("W", str(row.get("Status", "")), flags=re.IGNORECASE))
        punch_exists = has_attendance_punch(row)
        if status_has_w or punch_exists:
            worked_rows += 1

        if punch_exists and not status_has_w:
            check_in_column = get_column_by_alias(row, ["Check-in", "Check In", "In", "Time In"])
            check_out_column = get_column_by_alias(row, ["Check-out", "Check Out", "Out", "Time Out"])
            punch_only_rows.append(
                {
                    "Date": row.get("Date", ""),
                    "Status": row.get("Status", ""),
                    "Check-in": row.get(check_in_column or "", ""),
                    "Check-out": row.get(check_out_column or "", ""),
                }
            )

    return worked_rows, punch_only_rows


def format_punch_only_rows(rows: List[Dict[str, object]]) -> str:
    if not rows:
        return ""

    formatted = []
    for row in rows[:6]:
        formatted.append(
            f"{row.get('Date', '')} / Status {row.get('Status', '')} / "
            f"In {row.get('Check-in', '')} / Out {row.get('Check-out', '')}"
        )

    if len(rows) > 6:
        formatted.append(f"... and {len(rows) - 6} more")

    return "; ".join(formatted)


def format_issue_rows(rows: List[Dict[str, object]]) -> str:
    if not rows:
        return ""

    formatted = []
    for row in rows[:6]:
        formatted.append(
            f"{row.get('Date', '')} / {row.get('Weekday', '')} / "
            f"In {row.get('Check-in', '')} / Out {row.get('Check-out', '')}"
        )

    if len(rows) > 6:
        formatted.append(f"... and {len(rows) - 6} more")

    return "; ".join(formatted)


def auto_poya_hours(attendance_df: pd.DataFrame, poya_date: dt.date, poya_ot_day_hours: float) -> float:
    if "Date" not in attendance_df.columns:
        return 0.0

    hours = 0.0
    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if attendance_date == poya_date and row_is_worked(row):
            worked_hours = row_worked_duration(row)
            if poya_ot_day_hours > 0:
                hours += min(worked_hours or poya_ot_day_hours, poya_ot_day_hours)
            else:
                hours += worked_hours

    return round(hours, 2)


def auto_sunday_sot_hours(attendance_df: pd.DataFrame, excluded_dates: set[dt.date]) -> Tuple[float, List[Dict[str, object]]]:
    if "Date" not in attendance_df.columns:
        return 0.0, []

    hours = 0.0
    missing_rows: List[Dict[str, object]] = []
    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if not attendance_date or attendance_date in excluded_dates:
            continue
        if attendance_date.weekday() != 6:
            continue

        if has_complete_attendance_punch(row):
            hours += sunday_worked_hours_for_row(row)
        elif row_is_worked(row):
            missing_rows.append(special_row_warning_payload(row, attendance_date))

    return round(hours, 2), missing_rows


def saturday_ot_hours_for_row(row: pd.Series) -> Tuple[float, bool]:
    if not row_is_saturday(row):
        return 0.0, False

    check_in_time = get_check_time(row, "in")
    check_out_time = get_check_time(row, "out")
    if not check_in_time or not check_out_time:
        return 0.0, row_is_worked(row)

    saturday_end = dt.time(13, 0)
    if check_out_time <= saturday_end:
        return 0.0, False

    ot_start = max(check_in_time, saturday_end)
    return round(clock_duration_hours(ot_start, check_out_time), 2), False


def auto_saturday_ot_hours(attendance_df: pd.DataFrame, excluded_dates: set[dt.date]) -> Tuple[float, List[Dict[str, object]]]:
    if "Date" not in attendance_df.columns:
        return 0.0, []

    hours = 0.0
    missing_rows: List[Dict[str, object]] = []
    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if not attendance_date or attendance_date in excluded_dates or attendance_date.weekday() != 5:
            continue

        row_hours, missing_punch = saturday_ot_hours_for_row(row)
        hours += row_hours
        if missing_punch:
            missing_rows.append(special_row_warning_payload(row, attendance_date))

    return round(hours, 2), missing_rows


def uploaded_normal_ot_hours(attendance_df: pd.DataFrame, excluded_dates: set[dt.date]) -> float:
    hours = 0.0
    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if attendance_date in excluded_dates or row_is_saturday(row) or row_is_sunday(row):
            continue
        hours += to_decimal_hours(row.get("OT"))

    return round(hours, 2)


def special_day_preview(attendance_df: pd.DataFrame, excluded_dates: set[dt.date]) -> pd.DataFrame:
    rows: List[Dict[str, object]] = []
    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if not attendance_date:
            continue

        check_in_column = get_column_by_alias(row, ["Check-in", "Check In", "In", "Time In", "Clock In"])
        check_out_column = get_column_by_alias(row, ["Check-out", "Check Out", "Out", "Time Out", "Clock Out"])

        if attendance_date.weekday() == 6:
            sot_hours = sunday_worked_hours_for_row(row) if has_complete_attendance_punch(row) else 0.0
            rows.append(
                {
                    "Date": row.get("Date", ""),
                    "Day Type": "Sunday SOT",
                    "Status": row.get("Status", ""),
                    "Check-in": row.get(check_in_column or "", ""),
                    "Check-out": row.get(check_out_column or "", ""),
                    "Sunday SOT Hours": round(sot_hours, 2),
                    "Saturday OT Hours": 0.0,
                    "Note": "Sunday is excluded from normal worked days.",
                }
            )
        elif attendance_date.weekday() == 5 and attendance_date not in excluded_dates:
            saturday_ot, missing_punch = saturday_ot_hours_for_row(row)
            note = (
                "Missing check-in/check-out; review manually."
                if missing_punch
                else "Saturday OT is time after 1:00 PM."
            )
            rows.append(
                {
                    "Date": row.get("Date", ""),
                    "Day Type": "Saturday",
                    "Status": row.get("Status", ""),
                    "Check-in": row.get(check_in_column or "", ""),
                    "Check-out": row.get(check_out_column or "", ""),
                    "Sunday SOT Hours": 0.0,
                    "Saturday OT Hours": round(saturday_ot, 2),
                    "Note": note,
                }
            )

    return pd.DataFrame(rows)


def special_row_warning_payload(row: pd.Series, attendance_date: dt.date) -> Dict[str, object]:
    check_in_column = get_column_by_alias(row, ["Check-in", "Check In", "In", "Time In", "Clock In"])
    check_out_column = get_column_by_alias(row, ["Check-out", "Check Out", "Out", "Time Out", "Clock Out"])
    return {
        "Date": row.get("Date", attendance_date.isoformat()),
        "Weekday": attendance_date.strftime("%A"),
        "Status": row.get("Status", ""),
        "Check-in": row.get(check_in_column or "", ""),
        "Check-out": row.get(check_out_column or "", ""),
    }


def adjusted_late_hours(
    attendance_df: pd.DataFrame,
    grace_minutes: float,
    excluded_dates: set[dt.date] | None = None,
) -> float:
    excluded_dates = excluded_dates or set()
    grace_hours = max(grace_minutes, 0) / 60
    hours = 0.0

    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if attendance_date in excluded_dates or row_is_sunday(row) or not row_is_worked(row):
            continue
        late_hours = to_decimal_hours(row.get("Late"))
        if late_hours > 0:
            hours += max(late_hours - grace_hours, 0)

    return round(hours, 2)


def row_is_absent_status(row: pd.Series) -> bool:
    status = str(row.get("Status", "")).strip().upper()
    normalized = normalize_column_name(status)
    if normalized in {"a", "absent", "no pay", "nopay", "no salary"}:
        return True
    return bool(re.search(r"(^|[^A-Z])A([^A-Z]|$)", status))


def missed_work_day_summary(
    attendance_df: pd.DataFrame,
    excluded_dates: set[dt.date] | None = None,
) -> Tuple[int, List[Dict[str, object]]]:
    excluded_dates = excluded_dates or set()
    missed_work_rows: List[Dict[str, object]] = []

    for _, row in attendance_df.iterrows():
        attendance_date = row_date(row)
        if not attendance_date or attendance_date in excluded_dates or row_is_sunday(row):
            continue

        if row_is_absent_status(row):
            missed_work_rows.append(
                {
                    "Date": row.get("Date", attendance_date.isoformat()),
                    "Weekday": attendance_date.strftime("%A"),
                    "Status": row.get("Status", ""),
                }
            )

    return len(missed_work_rows), missed_work_rows


def arrival_allowance_deduction(
    full_arrival_allowance: float,
    missed_work_days: int,
    deduction_per_missed_work_day: float,
) -> float:
    raw_deduction = max(float(missed_work_days) * deduction_per_missed_work_day, 0)
    return min(raw_deduction, full_arrival_allowance)


def calculated_arrival_allowance(
    full_arrival_allowance: float,
    missed_work_days: int,
    deduction_per_missed_work_day: float,
) -> float:
    deduction = arrival_allowance_deduction(
        full_arrival_allowance,
        missed_work_days,
        deduction_per_missed_work_day,
    )
    return max(full_arrival_allowance - deduction, 0)


def calculate_salary(
    worked_days: int,
    normal_ot_hours: float,
    poya_ot_hours: float,
    saturday_ot_hours: float,
    late_hours: float,
    sunday_sot_hours: float,
    day_rate: float,
    ot_rate: float,
    sot_rate: float,
    full_arrival_allowance: float,
    missed_work_days: int,
    deduction_per_missed_work_day: float,
    bus_fee: float,
    advanced_fee: float,
    epf_deduction: float,
    employee: Dict[str, object],
    salary_month: str,
) -> Dict[str, object]:
    total_ot_hours = normal_ot_hours + poya_ot_hours + saturday_ot_hours
    payable_ot_hours = max(total_ot_hours - late_hours, 0)
    day_salary = worked_days * day_rate
    ot_salary = payable_ot_hours * ot_rate
    sot_salary = sunday_sot_hours * sot_rate
    allowance_deduction = arrival_allowance_deduction(
        full_arrival_allowance,
        missed_work_days,
        deduction_per_missed_work_day,
    )
    arrival_allowance = calculated_arrival_allowance(
        full_arrival_allowance,
        missed_work_days,
        deduction_per_missed_work_day,
    )
    gross_salary = day_salary + ot_salary + sot_salary + arrival_allowance + bus_fee
    net_salary = gross_salary - advanced_fee - epf_deduction

    return {
        "Employee ID": employee.get("employee_id", ""),
        "Employee Name": employee.get("name", ""),
        "NIC": employee.get("nic", ""),
        "Phone": employee.get("phone", ""),
        "Department": employee.get("department", ""),
        "Designation": employee.get("designation", ""),
        "Month": salary_month,
        "Auto Worked Days": worked_days,
        "Day Rate": day_rate,
        "Day Salary": day_salary,
        "Uploaded OT Hours": round(normal_ot_hours, 2),
        "Poya OT Added": round(poya_ot_hours, 2),
        "Saturday OT Hours": round(saturday_ot_hours, 2),
        "Total OT Hours": round(total_ot_hours, 2),
        "Late Hours": round(late_hours, 2),
        "Payable OT Hours": round(payable_ot_hours, 2),
        "OT Rate": ot_rate,
        "OT Salary": ot_salary,
        "Sunday SOT Hours": round(sunday_sot_hours, 2),
        "SOT Rate": sot_rate,
        "SOT Salary": sot_salary,
        "Full Arrival Allowance": full_arrival_allowance,
        "Missed Work Days": missed_work_days,
        "Deduction Per Missed Work Day": deduction_per_missed_work_day,
        "Arrival Allowance Deduction": allowance_deduction,
        "Calculated Arrival Allowance": arrival_allowance,
        "Bus Fee": bus_fee,
        "Gross Salary": gross_salary,
        "Advanced Fee": advanced_fee,
        "EPF Deduction": epf_deduction,
        "Net Salary": net_salary,
    }


def report_table(report: Dict[str, object]) -> pd.DataFrame:
    return pd.DataFrame([{"Field": key, "Value": value} for key, value in report.items()])


def format_report_value(key: str, value: object) -> str:
    money_fields = {
        "Day Rate",
        "Day Salary",
        "OT Rate",
        "OT Salary",
        "SOT Rate",
        "SOT Salary",
        "Full Arrival Allowance",
        "Deduction Per Missed Work Day",
        "Arrival Allowance Deduction",
        "Calculated Arrival Allowance",
        "Bus Fee",
        "Gross Salary",
        "Advanced Fee",
        "EPF Deduction",
        "Net Salary",
    }
    hour_fields = {
        "Uploaded OT Hours",
        "Poya OT Added",
        "Saturday OT Hours",
        "Total OT Hours",
        "Late Hours",
        "Payable OT Hours",
        "Sunday SOT Hours",
    }

    if key in money_fields:
        return money(float(value or 0))
    if key in hour_fields:
        return f"{float(value or 0):.2f}"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def build_excel_report(report: Dict[str, object], attendance_df: pd.DataFrame) -> bytes:
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
        report_df = report_table(report)
        report_df.to_excel(writer, sheet_name="Salary Report", index=False)
        attendance_df.to_excel(writer, sheet_name="Attendance Preview", index=False)

        workbook = writer.book
        report_sheet = writer.sheets["Salary Report"]
        money_format = workbook.add_format({"num_format": "#,##0.00"})
        header_format = workbook.add_format({"bold": True, "bg_color": "#E8EEF7"})
        title_format = workbook.add_format({"bold": True, "font_size": 13})

        report_sheet.write("A1", "Field", header_format)
        report_sheet.write("B1", "Value", header_format)
        report_sheet.set_column("A:A", 24)
        report_sheet.set_column("B:B", 22, money_format)
        report_sheet.write(len(report_df) + 3, 0, "Formula", title_format)
        report_sheet.write(
            len(report_df) + 4,
            0,
            "Gross Salary = Day Salary + OT Salary + SOT Salary + Calculated Arrival Allowance + Bus Fee; "
            "Net Salary = Gross Salary - Advanced Fee - EPF Deduction",
        )

        preview_sheet = writer.sheets["Attendance Preview"]
        preview_sheet.set_column(0, max(len(attendance_df.columns) - 1, 0), 16)

    return output.getvalue()


def build_pdf_report(report: Dict[str, object]) -> bytes:
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
    except ImportError as exc:
        raise RuntimeError("reportlab is required for PDF export.") from exc

    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4)
    page_width, page_height = A4
    margin = 28
    gap = 14
    content_width = page_width - (margin * 2)
    top = page_height - margin

    employee_name = format_report_value("Employee Name", report.get("Employee Name", ""))
    employee_id = format_report_value("Employee ID", report.get("Employee ID", ""))
    month = format_report_value("Month", report.get("Month", ""))
    net_salary = format_report_value("Net Salary", report.get("Net Salary", 0))

    pdf.setTitle("Final Salary Report")
    pdf.setFillColor(colors.HexColor("#111827"))
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(margin, top, "Final Salary Report")
    pdf.setFont("Helvetica", 8)
    pdf.setFillColor(colors.HexColor("#475569"))
    pdf.drawRightString(page_width - margin, top, "Net Salary = Gross Salary - Advanced Fee - EPF Deduction")

    header_y = top - 34
    header_h = 58
    pdf.setFillColor(colors.HexColor("#EEF2FF"))
    pdf.roundRect(margin, header_y - header_h, content_width, header_h, 8, fill=1, stroke=0)
    pdf.setFillColor(colors.HexColor("#1E293B"))
    pdf.setFont("Helvetica-Bold", 17)
    pdf.drawString(margin + 14, header_y - 22, employee_name)
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawString(margin + 14, header_y - 42, f"Employee ID: {employee_id}")
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawRightString(page_width - margin - 14, header_y - 24, f"Month: {month}")

    net_y = header_y - header_h - 14
    net_h = 54
    pdf.setFillColor(colors.HexColor("#DCFCE7"))
    pdf.roundRect(margin, net_y - net_h, content_width, net_h, 8, fill=1, stroke=0)
    pdf.setFillColor(colors.HexColor("#14532D"))
    pdf.setFont("Helvetica-Bold", 13)
    pdf.drawString(margin + 14, net_y - 21, "NET SALARY")
    pdf.setFont("Helvetica-Bold", 25)
    pdf.drawRightString(page_width - margin - 14, net_y - 31, net_salary)

    excluded = {"Employee Name", "Employee ID", "Net Salary"}
    detail_items = [(key, format_report_value(key, value)) for key, value in report.items() if key not in excluded]
    rows_per_col = max((len(detail_items) + 1) // 2, 1)
    table_top = net_y - net_h - 22
    formula_h = 18
    table_bottom = margin + formula_h + 8
    table_h = max(table_top - table_bottom, 120)
    row_h = min(17, max(7.5, table_h / rows_per_col))
    font_size = min(8.4, max(4.8, row_h - 3.6))
    col_w = (content_width - gap) / 2
    label_w = col_w * 0.52

    pdf.setFont("Helvetica-Bold", 10)
    pdf.setFillColor(colors.HexColor("#111827"))
    pdf.drawString(margin, table_top + 8, "Salary Breakdown")

    for index, (key, value) in enumerate(detail_items):
        col = 0 if index < rows_per_col else 1
        row = index if col == 0 else index - rows_per_col
        x = margin + col * (col_w + gap)
        y = table_top - (row + 1) * row_h

        fill = colors.HexColor("#F8FAFC") if row % 2 == 0 else colors.white
        if key in {"Gross Salary", "Advanced Fee", "EPF Deduction"}:
            fill = colors.HexColor("#EFF6FF")
        pdf.setFillColor(fill)
        pdf.rect(x, y, col_w, row_h, fill=1, stroke=0)
        pdf.setStrokeColor(colors.HexColor("#CBD5E1"))
        pdf.rect(x, y, col_w, row_h, fill=0, stroke=1)

        pdf.setFillColor(colors.HexColor("#334155"))
        pdf.setFont("Helvetica-Bold", font_size)
        pdf.drawString(x + 5, y + max(2, (row_h - font_size) / 2), str(key)[:32])
        pdf.setFillColor(colors.HexColor("#0F172A"))
        pdf.setFont("Helvetica", font_size)
        pdf.drawRightString(x + col_w - 5, y + max(2, (row_h - font_size) / 2), str(value)[:34])

    pdf.setFillColor(colors.HexColor("#475569"))
    pdf.setFont("Helvetica", 7)
    pdf.drawString(
        margin,
        margin,
        "Gross Salary includes Calculated Arrival Allowance + Bus Fee. Net Salary = Gross Salary - Advanced Fee - EPF Deduction",
    )
    pdf.showPage()
    pdf.save()
    return output.getvalue()


def printable_report_html(report: Dict[str, object]) -> str:
    employee_name = html.escape(format_report_value("Employee Name", report.get("Employee Name", "")))
    employee_id = html.escape(format_report_value("Employee ID", report.get("Employee ID", "")))
    month = html.escape(format_report_value("Month", report.get("Month", "")))
    net_salary = html.escape(format_report_value("Net Salary", report.get("Net Salary", 0)))
    detail_rows = []
    for key, value in report.items():
        if key in {"Employee Name", "Employee ID", "Net Salary"}:
            continue
        detail_rows.append(
            f"""
            <div class="row">
              <div class="label">{html.escape(str(key))}</div>
              <div class="value">{html.escape(format_report_value(key, value))}</div>
            </div>
            """
        )

    return f"""
    <!doctype html>
    <html>
    <head>
      <style>
        body {{
          font-family: Arial, sans-serif;
          color: #111827;
          margin: 0;
          padding: 14px;
          background: #ffffff;
        }}
        .sheet {{
          width: 100%;
          max-width: 780px;
          margin: 0 auto;
        }}
        .toolbar {{
          margin-bottom: 16px;
        }}
        button {{
          background: #2563eb;
          border: 0;
          color: #ffffff;
          padding: 10px 14px;
          border-radius: 6px;
          font-size: 14px;
          cursor: pointer;
        }}
        h1 {{
          font-size: 20px;
          margin: 0 0 10px;
        }}
        .employee {{
          background: #eef2ff;
          border-radius: 8px;
          padding: 12px 14px;
          margin-bottom: 10px;
        }}
        .employee-name {{
          font-size: 23px;
          font-weight: 800;
          line-height: 1.1;
        }}
        .employee-meta {{
          display: flex;
          justify-content: space-between;
          gap: 12px;
          margin-top: 7px;
          font-size: 15px;
          font-weight: 800;
        }}
        .net {{
          background: #dcfce7;
          color: #14532d;
          border-radius: 8px;
          padding: 12px 14px;
          margin-bottom: 12px;
          display: flex;
          justify-content: space-between;
          align-items: center;
        }}
        .net-label {{
          font-size: 15px;
          font-weight: 800;
          letter-spacing: .04em;
        }}
        .net-value {{
          font-size: 34px;
          font-weight: 900;
          line-height: 1;
        }}
        .section-title {{
          font-size: 13px;
          font-weight: 800;
          margin: 0 0 6px;
        }}
        .details {{
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 5px 10px;
          width: 100%;
        }}
        .row {{
          display: grid;
          grid-template-columns: minmax(0, 1.05fr) minmax(0, .95fr);
          border: 1px solid #cbd5e1;
          min-height: 23px;
          align-items: center;
          background: #ffffff;
        }}
        .label {{
          background: #f1f5f9;
          height: 100%;
          display: flex;
          align-items: center;
          padding: 3px 7px;
          font-weight: 800;
          font-size: 11px;
        }}
        .value {{
          padding: 3px 7px;
          text-align: right;
          font-size: 11px;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }}
        .formula {{
          margin-top: 9px;
          font-size: 10px;
          color: #475569;
        }}
        @media print {{
          @page {{
            size: A4;
            margin: 8mm;
          }}
          .toolbar {{
            display: none;
          }}
          body {{
            padding: 0;
          }}
          .sheet {{
            max-width: none;
          }}
          .details {{
            gap: 3px 8px;
          }}
          .row {{
            min-height: 18px;
          }}
          .label,
          .value {{
            font-size: 9px;
            padding: 2px 5px;
          }}
          .employee-name {{
            font-size: 21px;
          }}
          .net-value {{
            font-size: 31px;
          }}
        }}
      </style>
    </head>
    <body>
      <div class="toolbar">
        <button onclick="window.print()">Print Salary Report</button>
      </div>
      <div class="sheet">
        <h1>Final Salary Report</h1>
        <div class="employee">
          <div class="employee-name">{employee_name}</div>
          <div class="employee-meta">
            <span>Employee ID: {employee_id}</span>
            <span>Month: {month}</span>
          </div>
        </div>
        <div class="net">
          <div class="net-label">NET SALARY</div>
          <div class="net-value">{net_salary}</div>
        </div>
        <div class="section-title">Salary Breakdown</div>
        <div class="details">{''.join(detail_rows)}</div>
        <div class="formula">Gross Salary includes Calculated Arrival Allowance + Bus Fee. Net Salary = Gross Salary - Advanced Fee - EPF Deduction</div>
      </div>
    </body>
    </html>
    """


def first_non_empty(series: pd.Series, fallback: str) -> str:
    values = series.dropna().astype(str).map(str.strip)
    values = values[values != ""]
    return values.iloc[0] if not values.empty else fallback


def render_breakdown(report: Dict[str, object]) -> None:
    metric_columns = st.columns(4)
    metric_columns[0].metric("Auto Worked Days", report["Auto Worked Days"])
    metric_columns[1].metric("Payable OT Hours", f'{report["Payable OT Hours"]:.2f}')
    metric_columns[2].metric("Day Salary", money(float(report["Day Salary"])))
    metric_columns[3].metric("Net Salary", money(float(report["Net Salary"])))

    display_rows = []
    money_fields = {
        "Day Rate",
        "Day Salary",
        "OT Rate",
        "OT Salary",
        "SOT Rate",
        "SOT Salary",
        "Full Arrival Allowance",
        "Deduction Per Missed Work Day",
        "Arrival Allowance Deduction",
        "Calculated Arrival Allowance",
        "Bus Fee",
        "Gross Salary",
        "Advanced Fee",
        "EPF Deduction",
        "Net Salary",
    }
    for key, value in report.items():
        if key in money_fields:
            value = money(float(value))
        display_rows.append({"Field": key, "Value": value})

    st.dataframe(pd.DataFrame(display_rows), hide_index=True, use_container_width=True)


def registration_page(employees: List[Dict[str, object]]) -> None:
    st.header("Register Employee")
    st.caption("Register employees one by one. After registration, open the employee profile to upload attendance.")

    with st.form("register_employee_form", clear_on_submit=True):
        columns = st.columns(2)
        with columns[0]:
            name = st.text_input("Employee Name *")
            nic = st.text_input("NIC")
            phone = st.text_input("Phone")
            department = st.text_input("Department")
        with columns[1]:
            designation = st.text_input("Designation")
            join_date = st.date_input("Join Date", value=dt.date.today())
            status = st.selectbox("Employee Status", ["Active", "Inactive"])
            address = st.text_area("Address", height=78)

        st.subheader("Default Salary Settings")
        rate_columns = st.columns(6)
        with rate_columns[0]:
            day_rate = st.number_input("Day Rate", min_value=0.0, value=2308.0, step=1.0)
        with rate_columns[1]:
            ot_rate = st.number_input("OT Rate", min_value=0.0, value=250.0, step=1.0)
        with rate_columns[2]:
            sot_rate = st.number_input("SOT Rate", min_value=0.0, value=250.0, step=1.0)
        with rate_columns[3]:
            full_arrival_allowance = st.number_input(
                "Full Arrival Allowance",
                min_value=0.0,
                value=6000.0,
                step=100.0,
            )
        with rate_columns[4]:
            bus_fee = st.number_input("Bus Fee", min_value=0.0, value=3000.0, step=100.0)
        with rate_columns[5]:
            epf_deduction = st.number_input("EPF Deduction", min_value=0.0, value=0.0, step=100.0)

        st.subheader("Default Calculation Rules")
        rule_columns = st.columns(3)
        with rule_columns[0]:
            deduction_per_missed_work_day = st.number_input(
                "Deduction Per Missed Work Day",
                min_value=0.0,
                value=3000.0,
                step=100.0,
            )
        with rule_columns[1]:
            poya_ot_day_hours = st.number_input(
                "Poya OT Day Hours",
                min_value=0.0,
                value=6.0,
                step=0.5,
                help="Maximum OT hours added for each selected Poya work day.",
            )
        with rule_columns[2]:
            late_grace_minutes = st.number_input(
                "Late Grace Minutes",
                min_value=0.0,
                value=10.0,
                step=1.0,
                help="This many minutes are ignored from each late entry before summing late hours.",
            )

        submitted = st.form_submit_button("Register Employee", use_container_width=True)

    if not submitted:
        return

    if not name.strip():
        st.error("Employee Name is required.")
        return

    employee = {
        "employee_id": next_employee_id(employees),
        "name": name.strip(),
        "nic": nic.strip(),
        "phone": phone.strip(),
        "department": department.strip(),
        "designation": designation.strip(),
        "join_date": join_date.isoformat(),
        "status": status,
        "address": address.strip(),
        "day_rate": float(day_rate),
        "ot_rate": float(ot_rate),
        "sot_rate": float(sot_rate),
        "full_arrival_allowance": float(full_arrival_allowance),
        "deduction_per_missed_work_day": float(deduction_per_missed_work_day),
        "bus_fee": float(bus_fee),
        "epf_deduction": float(epf_deduction),
        "poya_ot_day_hours": float(poya_ot_day_hours),
        "late_grace_minutes": float(late_grace_minutes),
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    employees.append(employee)
    save_employees(employees)
    st.success(f"Registered {employee['name']} as {employee['employee_id']}.")


def all_employees_page(employees: List[Dict[str, object]]) -> None:
    st.header("All Employees")
    if not employees:
        st.info("No employees registered yet.")
        return

    rows = []
    for employee in employees:
        rows.append(
            {
                "Employee ID": employee.get("employee_id", ""),
                "Name": employee.get("name", ""),
                "NIC": employee.get("nic", ""),
                "Phone": employee.get("phone", ""),
                "Department": employee.get("department", ""),
                "Designation": employee.get("designation", ""),
                "Status": employee.get("status", ""),
                "Day Rate": employee.get("day_rate", 0),
                "OT Rate": employee.get("ot_rate", 0),
                "SOT Rate": employee.get("sot_rate", employee.get("ot_rate", 0)),
                "Full Arrival Allowance": employee.get(
                    "full_arrival_allowance",
                    employee.get("full_allowance", employee.get("arrival_allowance", 6000)),
                ),
                "Deduction Per Missed Work Day": employee.get(
                    "deduction_per_missed_work_day",
                    employee.get("deduction_per_no_pay_day", 3000),
                ),
                "EPF Deduction": money(float(employee.get("epf_deduction", 0))),
                "Poya OT Day Hours": employee.get("poya_ot_day_hours", 6),
                "Late Grace Minutes": employee.get("late_grace_minutes", 10),
            }
        )

    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)


def edit_employee_details(
    employees: List[Dict[str, object]],
    employee: Dict[str, object],
    expanded: bool = False,
) -> Dict[str, object]:
    with st.expander("Edit employee details", expanded=expanded):
        with st.form(f"edit_employee_{employee['employee_id']}"):
            columns = st.columns(2)
            with columns[0]:
                name = st.text_input("Employee Name *", value=str(employee.get("name", "")))
                nic = st.text_input("NIC", value=str(employee.get("nic", "")))
                phone = st.text_input("Phone", value=str(employee.get("phone", "")))
                department = st.text_input("Department", value=str(employee.get("department", "")))
            with columns[1]:
                designation = st.text_input("Designation", value=str(employee.get("designation", "")))
                join_date_text = str(employee.get("join_date", dt.date.today().isoformat()))
                try:
                    join_date_default = dt.date.fromisoformat(join_date_text)
                except ValueError:
                    join_date_default = dt.date.today()
                join_date = st.date_input("Join Date", value=join_date_default)
                status = st.selectbox(
                    "Employee Status",
                    ["Active", "Inactive"],
                    index=0 if employee.get("status", "Active") == "Active" else 1,
                )
                address = st.text_area("Address", value=str(employee.get("address", "")), height=78)

            rate_columns = st.columns(6)
            with rate_columns[0]:
                day_rate = st.number_input(
                    "Day Rate",
                    min_value=0.0,
                    value=float(employee.get("day_rate", 2308.0)),
                    step=1.0,
                )
            with rate_columns[1]:
                ot_rate = st.number_input(
                    "OT Rate",
                    min_value=0.0,
                    value=float(employee.get("ot_rate", 250.0)),
                    step=1.0,
                )
            with rate_columns[2]:
                sot_rate = st.number_input(
                    "SOT Rate",
                    min_value=0.0,
                    value=float(employee.get("sot_rate", employee.get("ot_rate", 250.0))),
                    step=1.0,
                )
            with rate_columns[3]:
                full_arrival_allowance = st.number_input(
                    "Full Arrival Allowance",
                    min_value=0.0,
                    value=float(
                        employee.get(
                            "full_arrival_allowance",
                            employee.get("full_allowance", employee.get("arrival_allowance", 6000.0)),
                        )
                    ),
                    step=100.0,
                )
            with rate_columns[4]:
                bus_fee = st.number_input(
                    "Bus Fee",
                    min_value=0.0,
                    value=float(employee.get("bus_fee", 3000.0)),
                    step=100.0,
                )
            with rate_columns[5]:
                epf_deduction = st.number_input(
                    "EPF Deduction",
                    min_value=0.0,
                    value=float(employee.get("epf_deduction", 0.0)),
                    step=100.0,
                )

            rule_columns = st.columns(3)
            with rule_columns[0]:
                deduction_per_missed_work_day = st.number_input(
                    "Deduction Per Missed Work Day",
                    min_value=0.0,
                    value=float(
                        employee.get(
                            "deduction_per_missed_work_day",
                            employee.get("deduction_per_no_pay_day", 3000.0),
                        )
                    ),
                    step=100.0,
                )
            with rule_columns[1]:
                poya_ot_day_hours = st.number_input(
                    "Poya OT Day Hours",
                    min_value=0.0,
                    value=float(employee.get("poya_ot_day_hours", 6.0)),
                    step=0.5,
                    help="Maximum OT hours added for each selected Poya work day.",
                )
            with rule_columns[2]:
                late_grace_minutes = st.number_input(
                    "Late Grace Minutes",
                    min_value=0.0,
                    value=float(employee.get("late_grace_minutes", 10.0)),
                    step=1.0,
                    help="This many minutes are ignored from each late entry before summing late hours.",
                )

            saved = st.form_submit_button("Save Employee Details", use_container_width=True)

        if saved:
            if not name.strip():
                st.error("Employee Name is required.")
            else:
                employee.update(
                    {
                        "name": name.strip(),
                        "nic": nic.strip(),
                        "phone": phone.strip(),
                        "department": department.strip(),
                        "designation": designation.strip(),
                        "join_date": join_date.isoformat(),
                        "status": status,
                        "address": address.strip(),
                        "day_rate": float(day_rate),
                        "ot_rate": float(ot_rate),
                        "sot_rate": float(sot_rate),
                        "full_arrival_allowance": float(full_arrival_allowance),
                        "deduction_per_missed_work_day": float(deduction_per_missed_work_day),
                        "bus_fee": float(bus_fee),
                        "epf_deduction": float(epf_deduction),
                        "poya_ot_day_hours": float(poya_ot_day_hours),
                        "late_grace_minutes": float(late_grace_minutes),
                        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
                    }
                )
                update_employee(employees, employee)
                st.success("Employee details saved.")

    return employee


def employee_selectbox(employees: List[Dict[str, object]], key: str) -> Dict[str, object]:
    active_first = sorted(
        employees,
        key=lambda item: (str(item.get("status", "")) != "Active", str(item.get("name", "")).lower()),
    )
    labels = {
        f"{employee.get('employee_id', '')} - {employee.get('name', '')}": employee.get("employee_id", "")
        for employee in active_first
    }
    selected_label = st.selectbox("Select Employee", list(labels.keys()), key=key)
    employee_id = str(labels[selected_label])
    return find_employee(employees, employee_id)


def profile_header(employee: Dict[str, object]) -> None:
    st.header(f"{employee.get('name', '')} Profile")
    columns = st.columns(6)
    columns[0].metric("Employee ID", str(employee.get("employee_id", "")))
    columns[1].metric("Status", str(employee.get("status", "")))
    columns[2].metric("Day Rate", money(float(employee.get("day_rate", 0))))
    columns[3].metric("OT Rate", money(float(employee.get("ot_rate", 0))))
    columns[4].metric("SOT Rate", money(float(employee.get("sot_rate", employee.get("ot_rate", 0)))))
    columns[5].metric("EPF Deduction", money(float(employee.get("epf_deduction", 0))))

    details = pd.DataFrame(
        [
            {"Field": "NIC", "Value": employee.get("nic", "")},
            {"Field": "Phone", "Value": employee.get("phone", "")},
            {"Field": "Department", "Value": employee.get("department", "")},
            {"Field": "Designation", "Value": employee.get("designation", "")},
            {"Field": "Join Date", "Value": employee.get("join_date", "")},
            {
                "Field": "Full Arrival Allowance",
                "Value": money(
                    float(
                        employee.get(
                            "full_arrival_allowance",
                            employee.get("full_allowance", employee.get("arrival_allowance", 0)),
                        )
                    )
                ),
            },
            {
                "Field": "Deduction Per Missed Work Day",
                "Value": money(
                    float(
                        employee.get(
                            "deduction_per_missed_work_day",
                            employee.get("deduction_per_no_pay_day", 3000),
                        )
                    )
                ),
            },
            {"Field": "Bus Fee", "Value": money(float(employee.get("bus_fee", 0)))},
            {"Field": "EPF Deduction", "Value": money(float(employee.get("epf_deduction", 0)))},
            {"Field": "Poya OT Day Hours", "Value": employee.get("poya_ot_day_hours", 6)},
            {"Field": "Late Grace Minutes", "Value": employee.get("late_grace_minutes", 10)},
        ]
    )
    st.dataframe(details, hide_index=True, use_container_width=True)


def salary_generator(employee: Dict[str, object], employees: List[Dict[str, object]]) -> None:
    st.subheader("Generate Salary")
    st.caption("Upload this employee's attendance file, confirm/edit the preview, then generate the salary report.")

    uploaded_file = st.file_uploader(
        "Upload attendance file for this employee",
        type=["csv", "xls", "xlsx", "xlsm", "xlsb", "xlx", "pdf"],
        key=f"attendance_upload_{employee['employee_id']}",
        help="Excel/CSV is preferred. PDF extraction uses pdfplumber first and Camelot if installed.",
    )

    if not uploaded_file:
        st.info("Upload an Excel, CSV, or PDF attendance file to calculate salary for this employee.")
        return

    try:
        raw_df, source_label, extraction_warnings = load_tabular_file(uploaded_file)
    except Exception as exc:
        st.error(str(exc))
        return

    if raw_df.empty:
        st.error("No attendance rows were found in the uploaded file.")
        return

    raw_df.columns = make_unique_columns(raw_df.columns.tolist())
    st.success(f"Loaded {len(raw_df)} rows from {source_label}.")

    for warning in extraction_warnings:
        st.warning(warning)

    key_prefix = f"{employee['employee_id']}_{re.sub(r'[^A-Za-z0-9_]+', '_', uploaded_file.name)}"
    detected_mapping = guess_mapping(raw_df)
    missing_columns = missing_required_columns(detected_mapping)

    if missing_columns:
        st.warning(
            "Required columns are missing or could not be detected: "
            + ", ".join(missing_columns)
            + ". Map them below before continuing."
        )

    with st.expander("Column mapping", expanded=bool(missing_columns)):
        st.write("Map the uploaded columns to the calculator fields.")
        mapping = render_column_mapping(raw_df, detected_mapping, key_prefix)

    missing_columns = missing_required_columns(mapping)
    if missing_columns:
        st.error("Please map required columns: " + ", ".join(missing_columns))
        return

    mapped_df = apply_mapping(raw_df, mapping)

    st.subheader("Editable Attendance Preview")
    edited_df = st.data_editor(
        mapped_df,
        use_container_width=True,
        hide_index=True,
        num_rows="dynamic",
        key=f"{key_prefix}_attendance_editor",
    )

    month_default = first_non_empty(edited_df["Month"], "") if "Month" in edited_df.columns else ""
    if not month_default:
        month_default = dt.date.today().strftime("%Y-%m")

    poya_ot_day_hours = float(employee.get("poya_ot_day_hours", 6.0))
    late_grace_minutes = float(employee.get("late_grace_minutes", 10.0))
    employee_epf_deduction = float(employee.get("epf_deduction", 0.0))
    full_arrival_allowance = float(
        employee.get(
            "full_arrival_allowance",
            employee.get("full_allowance", employee.get("arrival_allowance", 6000.0)),
        )
    )
    deduction_per_missed_work_day = float(
        employee.get(
            "deduction_per_missed_work_day",
            employee.get("deduction_per_no_pay_day", 3000.0),
        )
    )

    input_columns = st.columns(2)
    with input_columns[0]:
        salary_month = st.text_input("Salary Month", value=month_default, key=f"{key_prefix}_month")
    with input_columns[1]:
        advanced_fee = st.number_input(
            "Advanced Fee",
            min_value=0.0,
            value=0.0,
            step=100.0,
            key=f"{key_prefix}_advanced_fee",
        )
    epf_deduction = employee_epf_deduction

    st.subheader("Poya / Sunday Options")
    saved_poya_enabled = bool(employee.get("poya_enabled", False))
    saved_poya_date = parse_attendance_date(employee.get("poya_date")) or dt.date.today()
    special_columns = st.columns(2)
    with special_columns[0]:
        poya_enabled = st.checkbox(
            "Add Poya day worked hours as OT",
            value=saved_poya_enabled,
            key=f"{key_prefix}_poya_enabled",
            help="Selected Poya date worked hours are automatically added to the normal OT total.",
        )
    with special_columns[1]:
        poya_date = st.date_input(
            "Poya Date",
            value=saved_poya_date,
            key=f"{key_prefix}_poya_date",
            disabled=not poya_enabled,
        )
    poya_settings_changed = False
    if poya_enabled != saved_poya_enabled:
        employee["poya_enabled"] = bool(poya_enabled)
        poya_settings_changed = True
    if poya_date.isoformat() != str(employee.get("poya_date", "")):
        employee["poya_date"] = poya_date.isoformat()
        poya_settings_changed = True
    if poya_settings_changed:
        update_employee(employees, employee)

    st.caption(
        f"Using employee rules: Poya OT Day Hours = {poya_ot_day_hours:g}, "
        f"Late Grace = {late_grace_minutes:g} minutes per late row, "
        f"EPF Deduction = {money(epf_deduction)}."
    )

    excluded_worked_dates: set[dt.date] = set()
    excluded_sot_dates: set[dt.date] = set()
    if poya_enabled:
        excluded_worked_dates.add(poya_date)
        excluded_sot_dates.add(poya_date)

    auto_worked_days, punch_only_rows = worked_day_summary(edited_df, excluded_worked_dates)
    auto_normal_ot_hours = uploaded_normal_ot_hours(edited_df, excluded_worked_dates)
    auto_poya_ot_hours = auto_poya_hours(edited_df, poya_date, poya_ot_day_hours) if poya_enabled else 0.0
    auto_saturday_hours, saturday_missing_rows = auto_saturday_ot_hours(edited_df, excluded_worked_dates)
    auto_late_hours = adjusted_late_hours(edited_df, late_grace_minutes)
    auto_sunday_hours, sunday_missing_rows = auto_sunday_sot_hours(edited_df, excluded_sot_dates)
    auto_total_ot_hours = round(auto_normal_ot_hours + auto_poya_ot_hours + auto_saturday_hours, 2)
    auto_missed_work_days, missed_work_rows = missed_work_day_summary(edited_df, excluded_worked_dates)

    if punch_only_rows:
        st.info(
            f"{len(punch_only_rows)} row(s) have check-in/check-out punches but Status is not W, "
            "so they are included as worked days: "
            + format_punch_only_rows(punch_only_rows)
        )

    if saturday_missing_rows:
        st.warning(
            "Some Saturday rows are missing check-in/check-out, so Saturday OT may need manual edit: "
            + format_issue_rows(saturday_missing_rows)
        )

    if sunday_missing_rows:
        st.warning(
            "Some Sunday rows look worked but are missing check-in/check-out, so SOT may need manual edit: "
            + format_issue_rows(sunday_missing_rows)
        )

    if missed_work_rows:
        missed_work_preview = "; ".join(
            f"{row.get('Date', '')} / {row.get('Weekday', '')} / Status {row.get('Status', '')}"
            for row in missed_work_rows[:8]
        )
        if len(missed_work_rows) > 8:
            missed_work_preview += f"; ... and {len(missed_work_rows) - 8} more"
        st.info(
            f"{len(missed_work_rows)} missed work day(s) detected for Arrival Allowance: "
            + missed_work_preview
        )

    if poya_enabled and "Date" not in edited_df.columns:
        st.warning("Poya OT auto calculation needs a Date column. Map Date to add Poya hours automatically.")
    if "Date" not in edited_df.columns:
        st.warning("Sunday SOT and Saturday OT automation need a Date column. Map Date or use manual override.")
    if not get_column_by_alias(edited_df, ["Check-in", "Check In", "In", "Time In", "Clock In"]) or not get_column_by_alias(
        edited_df, ["Check-out", "Check Out", "Out", "Time Out", "Clock Out"]
    ):
        st.warning(
            "Saturday OT and Sunday SOT work best with Check-in and Check-out columns. "
            "Map them or use manual override for special hours."
        )
    if ("Date" in edited_df.columns) and not get_column_by_alias(
        edited_df, ["Worked Hours", "Work", "Work Hours", "Hours", "Duty Hours", "Total Hours"]
    ):
        st.info("Worked Hours/Work is not mapped, so Poya/Sunday auto hours use the OT column as fallback.")

    special_preview_df = special_day_preview(edited_df, excluded_worked_dates)
    if not special_preview_df.empty:
        st.subheader("Sunday / Saturday Preview")
        st.dataframe(special_preview_df, hide_index=True, use_container_width=True)

    st.subheader("Arrival Allowance Calculation")
    allowance_columns = st.columns(5)
    allowance_columns[0].metric("Full Arrival Allowance", money(full_arrival_allowance))
    allowance_columns[2].metric("Deduction Per Missed Work Day", money(deduction_per_missed_work_day))
    with allowance_columns[1]:
        missed_work_days = st.number_input(
            "Missed Work Days",
            min_value=0,
            value=auto_missed_work_days,
            step=1,
            key=f"{key_prefix}_missed_work_days",
            help="Auto-counts non-Sunday absence/missed-work rows. You can edit this before final calculation.",
        )
    allowance_deduction = arrival_allowance_deduction(
        full_arrival_allowance,
        missed_work_days,
        deduction_per_missed_work_day,
    )
    calculated_allowance = calculated_arrival_allowance(
        full_arrival_allowance,
        missed_work_days,
        deduction_per_missed_work_day,
    )
    allowance_columns[3].metric("Arrival Allowance Deduction", money(allowance_deduction))
    allowance_columns[4].metric("Calculated Arrival Allowance", money(calculated_allowance))

    st.subheader("Calculation Values")
    auto_columns = st.columns(6)
    auto_columns[0].metric("Auto Worked Days", auto_worked_days)
    auto_columns[1].metric("Uploaded OT Hours", f"{auto_normal_ot_hours:.2f}")
    auto_columns[2].metric("Saturday OT Hours", f"{auto_saturday_hours:.2f}")
    auto_columns[3].metric("Total OT Hours", f"{auto_total_ot_hours:.2f}")
    auto_columns[4].metric("Late Hours", f"{auto_late_hours:.2f}")
    auto_columns[5].metric("Sunday SOT Hours", f"{auto_sunday_hours:.2f}")

    manual_override = st.checkbox(
        "Manually override worked days, uploaded OT, SOT, or late hours",
        key=f"{key_prefix}_manual_override",
    )

    if manual_override:
        override_columns = st.columns(5)
        with override_columns[0]:
            worked_days = st.number_input(
                "Auto Worked Days",
                min_value=0,
                value=auto_worked_days,
                step=1,
                key=f"{key_prefix}_worked_days",
            )
        with override_columns[1]:
            normal_ot_hours = st.number_input(
                "Uploaded OT Hours",
                min_value=0.0,
                value=float(auto_normal_ot_hours),
                step=0.25,
                format="%.2f",
                key=f"{key_prefix}_normal_ot",
            )
        with override_columns[2]:
            saturday_ot_hours = st.number_input(
                "Saturday OT Hours",
                min_value=0.0,
                value=float(auto_saturday_hours),
                step=0.25,
                format="%.2f",
                key=f"{key_prefix}_saturday_ot_hours",
            )
        with override_columns[3]:
            late_hours = st.number_input(
                "Late Hours",
                min_value=0.0,
                value=float(auto_late_hours),
                step=0.25,
                format="%.2f",
                key=f"{key_prefix}_late_hours",
            )
        with override_columns[4]:
            sunday_sot_hours = st.number_input(
                "Sunday SOT Hours",
                min_value=0.0,
                value=float(auto_sunday_hours),
                step=0.25,
                format="%.2f",
                key=f"{key_prefix}_sunday_sot_hours",
            )
        poya_ot_hours = auto_poya_ot_hours
    else:
        worked_days = auto_worked_days
        normal_ot_hours = auto_normal_ot_hours
        saturday_ot_hours = auto_saturday_hours
        late_hours = auto_late_hours
        poya_ot_hours = auto_poya_ot_hours
        sunday_sot_hours = auto_sunday_hours

    with st.expander("Time conversion examples"):
        st.dataframe(
            pd.DataFrame(
                [
                    {"Input": "2:30", "Decimal Hours": to_decimal_hours("2:30")},
                    {"Input": "0:45", "Decimal Hours": to_decimal_hours("0:45")},
                    {"Input": "4:18", "Decimal Hours": to_decimal_hours("4:18")},
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )

    confirmed = st.checkbox(
        "I confirm the preview and calculation values are correct.",
        key=f"{key_prefix}_confirmed",
    )
    if not confirmed:
        st.info("Confirm the reviewed values to generate the salary report.")
        return

    report = calculate_salary(
        worked_days=worked_days,
        normal_ot_hours=normal_ot_hours,
        poya_ot_hours=poya_ot_hours,
        saturday_ot_hours=saturday_ot_hours,
        late_hours=late_hours,
        sunday_sot_hours=sunday_sot_hours,
        day_rate=float(employee.get("day_rate", 2308.0)),
        ot_rate=float(employee.get("ot_rate", 250.0)),
        sot_rate=float(employee.get("sot_rate", employee.get("ot_rate", 250.0))),
        full_arrival_allowance=full_arrival_allowance,
        missed_work_days=missed_work_days,
        deduction_per_missed_work_day=deduction_per_missed_work_day,
        bus_fee=float(employee.get("bus_fee", 3000.0)),
        advanced_fee=advanced_fee,
        epf_deduction=epf_deduction,
        employee=employee,
        salary_month=salary_month.strip() or dt.date.today().strftime("%Y-%m"),
    )

    if normal_ot_hours + poya_ot_hours + saturday_ot_hours - late_hours < 0:
        st.warning("Total OT minus Late Hours is below zero, so Payable OT Hours has been set to 0.")

    st.subheader("Salary Breakdown")
    render_breakdown(report)

    excel_bytes = build_excel_report(report, edited_df)
    pdf_bytes = build_pdf_report(report)
    safe_employee = re.sub(r"[^A-Za-z0-9_-]+", "_", str(report["Employee Name"])).strip("_") or "employee"
    safe_month = re.sub(r"[^A-Za-z0-9_-]+", "_", str(report["Month"])).strip("_") or "month"

    download_columns = st.columns(2)
    with download_columns[0]:
        st.download_button(
            "Download Excel Report",
            data=excel_bytes,
            file_name=f"salary_report_{safe_employee}_{safe_month}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    with download_columns[1]:
        st.download_button(
            "Download PDF / Print Report",
            data=pdf_bytes,
            file_name=f"salary_report_{safe_employee}_{safe_month}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

    st.subheader("Print Preview")
    components.html(printable_report_html(report), height=680, scrolling=True)


def employee_profiles_page(employees: List[Dict[str, object]]) -> None:
    st.header("Employee Profiles")
    if not employees:
        st.info("Register an employee first.")
        return

    employee = employee_selectbox(employees, "profile_employee_select")

    if not employee:
        st.error("Selected employee could not be found.")
        return

    profile_header(employee)
    employee = edit_employee_details(employees, employee)
    salary_generator(employee, employees)


def edit_employee_page(employees: List[Dict[str, object]]) -> None:
    st.header("Edit Employee")
    st.caption("Select a registered employee and update registration details or default salary rates.")

    if not employees:
        st.info("No employees registered yet.")
        return

    employee = employee_selectbox(employees, "edit_employee_select")
    if not employee:
        st.error("Selected employee could not be found.")
        return

    profile_header(employee)
    edit_employee_details(employees, employee, expanded=True)


def main() -> None:
    st.title("Employee Attendance Salary System")
    st.caption("Register employees, open a profile, upload attendance, add Poya/Sunday options, then print or export.")

    employees = load_employees()

    with st.sidebar:
        st.header("Menu")
        page = st.radio(
            "Go to",
            ["Register Employee", "Edit Employee", "Employee Profiles", "All Employees"],
            label_visibility="collapsed",
        )
        st.divider()
        st.metric("Registered Employees", len(employees))
        st.info("Bus Fee is added. Advanced Fee and EPF Deduction are deducted.")

    if page == "Register Employee":
        registration_page(employees)
    elif page == "Edit Employee":
        edit_employee_page(employees)
    elif page == "Employee Profiles":
        employee_profiles_page(employees)
    else:
        all_employees_page(employees)


if __name__ == "__main__":
    main()
