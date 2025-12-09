import csv
import re
import sys
from typing import Any, Dict, List, Optional, Tuple


# -----------------------------
# Exceptions
# -----------------------------

class SQLParseError(Exception):
    """Raised when the SQL query string cannot be parsed."""


class SQLExecutionError(Exception):
    """Raised when there is an error during query execution."""


# -----------------------------
# Parsing
# -----------------------------

# Representation of WHERE clause
class WhereClause:
    def __init__(self, column: str, op: str, value: Any):
        self.column = column
        self.op = op
        self.value = value   # already parsed into numeric/str


# Representation of parsed query
class ParsedQuery:
    def __init__(
        self,
        select_cols: List[str],
        from_table: str,
        where_clause: Optional[WhereClause],
        is_count: bool,
        count_target: Optional[str],  # None or column name or "*"
    ):
        self.select_cols = select_cols
        self.from_table = from_table
        self.where_clause = where_clause
        self.is_count = is_count
        self.count_target = count_target


def parse_sql(query: str) -> ParsedQuery:
    """
    Parse a very small subset of SQL:
        SELECT <cols> FROM <table> [WHERE <col> <op> <value>];

    - <cols>:
        *           (all columns)
        col1, col2  (list of columns)
        COUNT(*) or COUNT(col)
    - <op>: =, !=, >, <, >=, <=
    - <value>: numeric (30, 3.14) or string in single quotes ('USA')

    Returns:
        ParsedQuery object.

    Raises:
        SQLParseError on invalid syntax.
    """
    original = query
    query = query.strip().rstrip(";").strip()
    if not query:
        raise SQLParseError("Empty query.")

    # Make a case-insensitive search for SELECT / FROM / WHERE
    upper = query.upper()

    if not upper.startswith("SELECT "):
        raise SQLParseError("Query must start with SELECT.")

    # Find FROM
    from_idx = upper.find(" FROM ")
    if from_idx == -1:
        raise SQLParseError("Missing FROM clause.")

    select_part = query[len("SELECT "):from_idx].strip()
    rest = query[from_idx + len(" FROM "):].strip()

    # Optional WHERE
    where_idx = rest.upper().find(" WHERE ")
    if where_idx == -1:
        from_part = rest.strip()
        where_part = None
    else:
        from_part = rest[:where_idx].strip()
        where_part = rest[where_idx + len(" WHERE "):].strip()

    if not from_part:
        raise SQLParseError("Missing table name after FROM.")

    table_name = from_part

    # Parse SELECT part: either columns or COUNT(...)
    is_count = False
    count_target = None
    select_cols: List[str] = []

    select_part_stripped = select_part.replace(" ", "")
    count_match = re.fullmatch(r"COUNT\((\*|[A-Za-z_][A-Za-z0-9_]*)\)", select_part_stripped, re.IGNORECASE)
    if count_match:
        # Aggregation query
        is_count = True
        count_target = count_match.group(1)
        # For COUNT queries, we output a single column "count"
        select_cols = ["count"]
    else:
        # Projection query
        if select_part.strip() == "*":
            select_cols = ["*"]
        else:
            # Split by commas for column list
            cols = [c.strip() for c in select_part.split(",") if c.strip()]
            if not cols:
                raise SQLParseError("No columns specified in SELECT.")
            select_cols = cols

    # Parse WHERE, if present
    where_clause = None
    if where_part:
        where_clause = parse_where(where_part)

    return ParsedQuery(
        select_cols=select_cols,
        from_table=table_name,
        where_clause=where_clause,
        is_count=is_count,
        count_target=count_target,
    )


def parse_where(where_str: str) -> WhereClause:
    """
    Parse a single WHERE condition:
        col <op> value

    Supported ops: =, !=, >, <, >=, <=
    Value may be numeric or a single-quoted string.

    Returns:
        WhereClause

    Raises:
        SQLParseError on invalid syntax.
    """
    # Operators to support. Order matters because >= must be checked before >
    operators = ["!=", ">=", "<=", "=", ">", "<"]

    # Find the operator in the where_str
    op = None
    op_pos = -1
    for candidate in operators:
        idx = where_str.find(candidate)
        if idx != -1:
            op = candidate
            op_pos = idx
            break

    if op is None:
        raise SQLParseError("WHERE clause must contain a comparison operator (=, !=, >, <, >=, <=).")

    left = where_str[:op_pos].strip()
    right = where_str[op_pos + len(op):].strip()

    if not left:
        raise SQLParseError("Missing column name in WHERE clause.")

    if not right:
        raise SQLParseError("Missing value in WHERE clause.")

    # Parse value: string in single quotes or numeric literal
    value = parse_value_literal(right)

    return WhereClause(column=left, op=op, value=value)


def parse_value_literal(token: str) -> Any:
    """
    Parse a literal token into either:
        - string (if surrounded by single quotes)
        - int or float (if numeric)
        - otherwise treated as bare string (e.g., unquoted word)

    Examples:
        'USA' -> "USA"
        30    -> 30
        3.14  -> 3.14
    """
    token = token.strip()

    # String literal: 'something'
    if len(token) >= 2 and token[0] == "'" and token[-1] == "'":
        return token[1:-1]

    # Try int
    try:
        return int(token)
    except ValueError:
        pass

    # Try float
    try:
        return float(token)
    except ValueError:
        pass

    # Fallback: bare word as string
    return token


# -----------------------------
# Data Loading
# -----------------------------

def load_csv(path: str) -> List[Dict[str, str]]:
    """
    Load a CSV file into memory as a list of dictionaries.

    Each row is a dict: {column_name: value_str}

    Raises:
        FileNotFoundError if path is invalid
        CSV-related errors if file is malformed
    """
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        reader.fieldnames = [
            (name.strip().replace(" ", "_") if name is not None else name)
            for name in reader.fieldnames
        ]
        rows = []
        for row in reader:
            # Strip whitespace from each value
            normalized_row = {
                key.replace(" ", "_"): value for key, value in row.items()
            }
            rows.append(normalized_row)
            
    return rows



# -----------------------------
# Execution Engine
# -----------------------------

def apply_where(rows: List[Dict[str, str]], where: Optional[WhereClause]) -> List[Dict[str, str]]:
    """
    Apply WHERE filtering to rows.
    """
    if where is None:
        return rows

    result = []
    for row in rows:
        if evaluate_condition(row, where):
            result.append(row)
    return result


def cast_for_comparison(value: str, target: Any) -> Any:
    """
    Attempt to cast row value string to numeric if target is numeric.
    Otherwise, return as string.
    """
    if isinstance(target, (int, float)):
        # Try to cast to int/float for numeric comparison
        try:
            if isinstance(target, int):
                return int(value)
            else:
                return float(value)
        except ValueError:
            # If numeric comparison requested but value is non-numeric, raise error
            raise SQLExecutionError(
                f"Type mismatch: cannot compare numeric value '{target}' "
                f"with non-numeric field '{value}'."
            )
    # String comparison
    return value


def evaluate_condition(row: Dict[str, str], where: WhereClause) -> bool:
    """
    Evaluate a single WHERE condition against one row.

    Raises:
        SQLExecutionError if column missing or type mismatch.
    """
    if where.column not in row:
        raise SQLExecutionError(f"Column '{where.column}' not found in table.")

    raw_val = row[where.column]
    comp_val = cast_for_comparison(raw_val, where.value)
    target = where.value
    op = where.op

    if op == "=":
        return comp_val == target
    elif op == "!=":
        return comp_val != target
    elif op == ">":
        return comp_val > target
    elif op == "<":
        return comp_val < target
    elif op == ">=":
        return comp_val >= target
    elif op == "<=":
        return comp_val <= target
    else:
        # Should never happen if parser is correct
        raise SQLExecutionError(f"Unsupported operator '{op}'.")


def execute_query(rows: List[Dict[str, str]], parsed: ParsedQuery) -> Tuple[List[str], List[List[Any]]]:
    """
    Execute a parsed query over in-memory rows.

    Returns:
        (headers, data_rows)
        - headers: list of column names
        - data_rows: list of lists (values in same order as headers)

    Raises:
        SQLExecutionError on invalid column names etc.
    """
    # 1. Filter
    filtered = apply_where(rows, parsed.where_clause)

    # 2. Aggregation vs normal projection
    if parsed.is_count:
        return execute_count_query(filtered, parsed)
    else:
        return execute_projection_query(filtered, parsed)


def execute_count_query(rows: List[Dict[str, str]], parsed: ParsedQuery) -> Tuple[List[str], List[List[Any]]]:
    """
    Execute COUNT(*) or COUNT(column_name).

    For COUNT(*) -> total number of rows
    For COUNT(col) -> number of non-null values in that column
    """
    assert parsed.is_count
    target = parsed.count_target
    header = ["count"]

    if target == "*":
        count = len(rows)
    else:
        col = target
        # Check column existence (if there are any rows)
        if rows and col not in rows[0]:
            raise SQLExecutionError(f"Column '{col}' not found for COUNT().")

        count = 0
        for r in rows:
            if col in r and r[col] not in (None, ""):
                count += 1

    return header, [[count]]


def execute_projection_query(rows: List[Dict[str, str]], parsed: ParsedQuery) -> Tuple[List[str], List[List[Any]]]:
    """
    Execute SELECT [cols] (non-aggregate).
    Supports:
        SELECT *  -> all columns in original order
        SELECT col1, col2
    """
    if not rows:
        # No rows, but we still need headers. If SELECT * and no rows,
        # we have no column info, so return empty headers.
        if parsed.select_cols == ["*"]:
            return [], []
        else:
            return parsed.select_cols, []

    # Determine headers
    if parsed.select_cols == ["*"]:
        # Keep DictReader column order
        headers = list(rows[0].keys())
        data = []
        for r in rows:
            data.append([r[h] for h in headers])
        return headers, data

    # Specific columns
    headers = parsed.select_cols
    # Validate columns exist
    for col in headers:
        if col not in rows[0]:
            raise SQLExecutionError(f"Column '{col}' not found in table.")

    data = []
    for r in rows:
        data.append([r[col] for col in headers])

    return headers, data


# -----------------------------
# Output Formatting
# -----------------------------

def format_table(headers: List[str], rows: List[List[Any]]) -> str:
    """
    Format tabular data as a simple ASCII table.
    """
    if not headers and not rows:
        return "(no data)"

    # Compute column widths
    cols = len(headers)
    widths = [len(h) for h in headers]

    for row in rows:
        for i, val in enumerate(row):
            widths[i] = max(widths[i], len(str(val)))

    # Build a separator
    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"

    # Header row
    header_cells = ["{:{w}}".format(h, w=w) for h, w in zip(headers, widths)]
    header_line = "| " + " | ".join(header_cells) + " |"

    # Data rows
    data_lines = []
    for row in rows:
        cells = ["{:{w}}".format(str(v), w=w) for v, w in zip(row, widths)]
        data_lines.append("| " + " | ".join(cells) + " |")

    # Combine
    parts = [sep, header_line, sep]
    parts.extend(data_lines)
    parts.append(sep)
    return "\n".join(parts)


# -----------------------------
# REPL (CLI)
# -----------------------------

def repl(rows: List[Dict[str, str]]) -> None:
    """
    Read-Eval-Print Loop for interacting with the SQL engine.
    """
    print("\nMini SQL Engine")
    print("Type SQL queries like:")
    print("  SELECT * FROM data;")
    print("  SELECT name, age FROM data WHERE age > 30;")
    print("  SELECT COUNT(*) FROM data;")
    print("  SELECT COUNT(country) FROM data WHERE age >= 18;")
    print("Type 'exit' or 'quit' to leave.\n")

    while True:
        try:
            line = input("sql> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not line:
            continue
        if line.lower() in ("exit", "quit"):
            print("Bye!")
            break

        try:
            parsed = parse_sql(line)
            headers, result_rows = execute_query(rows, parsed)
            print(format_table(headers, result_rows))
        except SQLParseError as e:
            print(f"[Parse Error] {e}")
        except SQLExecutionError as e:
            print(f"[Execution Error] {e}")
        except Exception as e:
            # Unexpected errors
            print(f"[Internal Error] {type(e).__name__}: {e}")


def main():
    if len(sys.argv) != 2:
        print("Usage: python engine.py <path_to_csv>")
        sys.exit(1)

    csv_path = sys.argv[1]
    try:
        rows = load_csv(csv_path)
    except FileNotFoundError:
        print(f"Error: File '{csv_path}' not found.")
        sys.exit(1)
    except Exception as e:
        print(f"Error loading CSV: {e}")
        sys.exit(1)

    print(f"Loaded {len(rows)} rows from '{csv_path}'.")
    repl(rows)


if __name__ == "__main__":
    main()
