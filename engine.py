import csv
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

# -----------------------------
# Exceptions
# -----------------------------

class SQLParseError(Exception):
    pass

class SQLExecutionError(Exception):
    pass


# -----------------------------
# Structures
# -----------------------------

class WhereClause:
    def __init__(self, column: str, op: str, value: Any):
        self.column = column
        self.op = op
        self.value = value

class ParsedQuery:
    def __init__(self, select_cols, from_table, where_clause, is_count, count_target):
        self.select_cols = select_cols
        self.from_table = from_table
        self.where_clause = where_clause
        self.is_count = is_count
        self.count_target = count_target


# -----------------------------
# Parsing
# -----------------------------

def parse_sql(query: str) -> ParsedQuery:
    original = query
    query = query.strip().rstrip(";").strip()
    if not query:
        raise SQLParseError("Empty query.")

    upper = query.upper()

    if not upper.startswith("SELECT "):
        raise SQLParseError("Query must start with SELECT.")

    # Parse SELECT / FROM
    from_idx = upper.find(" FROM ")
    if from_idx == -1:
        raise SQLParseError("Missing FROM clause.")

    select_part = query[len("SELECT "):from_idx].strip()
    rest = query[from_idx + len(" FROM "):].strip()

    # Parse WHERE
    where_idx = rest.upper().find(" WHERE ")
    if where_idx == -1:
        table_name = rest.strip()
        where_part = None
    else:
        table_name = rest[:where_idx].strip()
        where_part = rest[where_idx + len(" WHERE "):].strip()

    if not table_name:
        raise SQLParseError("Missing table name after FROM.")

    # SELECT fields or COUNT()
    is_count = False
    count_target = None

    select_no_spaces = select_part.replace(" ", "")
    count_match = re.fullmatch(r"COUNT\((\*|[A-Za-z_][A-Za-z0-9_]*)\)", select_no_spaces, re.IGNORECASE)

    if count_match:
        is_count = True
        count_target = count_match.group(1)
        select_cols = ["count"]
    else:
        if select_part.strip() == "*":
            select_cols = ["*"]
        else:
            cols = [c.strip() for c in select_part.split(",") if c.strip()]
            if not cols:
                raise SQLParseError("No columns specified in SELECT.")
            select_cols = cols

    where_clause = parse_where(where_part) if where_part else None

    return ParsedQuery(
        select_cols=select_cols,
        from_table=table_name,
        where_clause=where_clause,
        is_count=is_count,
        count_target=count_target
    )


def parse_where(where_str: str) -> WhereClause:
    operators = ["!=", ">=", "<=", "=", ">", "<"]
    op, op_pos = None, -1

    for candidate in operators:
        idx = where_str.find(candidate)
        if idx != -1:
            op = candidate
            op_pos = idx
            break

    if op is None:
        raise SQLParseError("Invalid WHERE operator.")

    left = where_str[:op_pos].strip()
    right = where_str[op_pos + len(op):].strip()

    if not left:
        raise SQLParseError("Missing column name in WHERE.")

    if not right:
        raise SQLParseError("Missing value in WHERE.")

    value = parse_value_literal(right)
    return WhereClause(left, op, value)


def parse_value_literal(token: str):
    token = token.strip()
    if len(token) >= 2 and token[0] == "'" and token[-1] == "'":
        return token[1:-1]

    try:
        return int(token)
    except ValueError:
        pass

    try:
        return float(token)
    except ValueError:
        pass

    return token


# -----------------------------
# CSV Loading
# -----------------------------

def load_csv(path: str) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        reader.fieldnames = [
            (name.strip().replace(" ", "_") if name else name)
            for name in reader.fieldnames
        ]
        rows = []
        for row in reader:
            normalized = {k.replace(" ", "_"): v for k, v in row.items()}
            rows.append(normalized)
    return rows


def load_all_tables(folder_path: str) -> Dict[str, List[Dict[str, str]]]:
    tables = {}
    if not os.path.exists(folder_path):
        raise FileNotFoundError(f"Folder '{folder_path}' does not exist.")

    for file in os.listdir(folder_path):
        if file.lower().endswith(".csv"):
            table_name = os.path.splitext(file)[0]
            try:
                rows = load_csv(os.path.join(folder_path, file))
                tables[table_name] = rows
            except Exception as e:
                print(f"Failed to load {file}: {e}")

    return tables


# -----------------------------
# Execution Engine
# -----------------------------

def apply_where(rows, where):
    if where is None:
        return rows
    return [r for r in rows if evaluate_condition(r, where)]


def cast_for_comparison(value: str, target: Any):
    if isinstance(target, (int, float)):
        try:
            return int(value) if isinstance(target, int) else float(value)
        except ValueError:
            raise SQLExecutionError(
                f"Cannot compare numeric target '{target}' with non-numeric '{value}'."
            )
    return value


def evaluate_condition(row, where):
    if where.column not in row:
        raise SQLExecutionError(f"Column '{where.column}' does not exist.")
    row_val = row[where.column]
    comp_val = cast_for_comparison(row_val, where.value)
    tgt = where.value

    match where.op:
        case "=": return comp_val == tgt
        case "!=": return comp_val != tgt
        case ">": return comp_val > tgt
        case "<": return comp_val < tgt
        case ">=": return comp_val >= tgt
        case "<=": return comp_val <= tgt
    raise SQLExecutionError(f"Unknown operator {where.op}")


def execute_query(all_tables, parsed: ParsedQuery):
    table = parsed.from_table
    if table not in all_tables:
        raise SQLExecutionError(f"Table '{table}' not found. Loaded tables: {', '.join(all_tables.keys())}")

    rows = all_tables[table]
    filtered = apply_where(rows, parsed.where_clause)

    return execute_count_query(filtered, parsed) if parsed.is_count \
        else execute_projection_query(filtered, parsed)


def execute_count_query(rows, parsed):
    tgt = parsed.count_target
    if tgt == "*":
        return ["count"], [[len(rows)]]

    if rows and tgt not in rows[0]:
        raise SQLExecutionError(f"Column '{tgt}' not found in COUNT().")

    cnt = sum(1 for r in rows if r.get(tgt) not in ("", None))
    return ["count"], [[cnt]]


def execute_projection_query(rows, parsed):
    if not rows:
        return ([], []) if parsed.select_cols == ["*"] else (parsed.select_cols, [])

    if parsed.select_cols == ["*"]:
        headers = list(rows[0].keys())
        data = [[r[h] for h in headers] for r in rows]
        return headers, data

    headers = parsed.select_cols
    for col in headers:
        if col not in rows[0]:
            raise SQLExecutionError(f"Column '{col}' not found.")

    data = [[r[col] for col in headers] for r in rows]
    return headers, data


# -----------------------------
# Formatting
# -----------------------------

def format_table(headers, rows):
    if not headers and not rows:
        return "(no data)"

    widths = [len(h) for h in headers]
    for row in rows:
        for i, val in enumerate(row):
            widths[i] = max(widths[i], len(str(val)))

    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    header_line = "| " + " | ".join(h.ljust(w) for h, w in zip(headers, widths)) + " |"

    data_lines = []
    for row in rows:
        cells = [str(v).ljust(w) for v, w in zip(row, widths)]
        data_lines.append("| " + " | ".join(cells) + " |")

    return "\n".join([sep, header_line, sep] + data_lines + [sep])


# -----------------------------
# REPL
# -----------------------------

def print_loaded_tables(tables):
    print("\nLoaded tables:")
    if not tables:
        print("  (none)")
        return

    for name, rows in tables.items():
        print(f"- {name} ({len(rows)} rows)")
        print(f"  Example: SELECT * FROM {name};")
    print()


def repl(all_tables):
    print("\nMini SQL Engine (multi-table)")
    print("Type SQL queries like:")
    print("  SELECT * FROM table;")
    print("  SELECT name FROM users WHERE age > 30;")
    print("  SELECT COUNT(*) FROM orders;")
    print("Type 'exit' to leave.\n")

    print_loaded_tables(all_tables)

    while True:
        try:
            line = input("sql> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting.")
            break

        if not line:
            continue
        if line.lower() in ("exit", "quit"):
            break

        try:
            parsed = parse_sql(line)
            headers, rows = execute_query(all_tables, parsed)
            print(format_table(headers, rows))
        except Exception as e:
            print(f"[Error] {e}")


def main():
    folder = "data"
    try:
        tables = load_all_tables(folder)
    except Exception as e:
        print(f"Failed to load tables: {e}")
        sys.exit(1)

    print(f"\nLoaded {len(tables)} tables from '{folder}'.")
    repl(tables)


if __name__ == "__main__":
    main()
