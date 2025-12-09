# Mini In-Memory SQL Engine (Python)

## Objective

This project is a simplified, in-memory SQL query engine written in Python.  
It demonstrates what happens inside a database when you execute a basic SQL query by:

- Parsing a subset of SQL
- Loading data from a CSV file
- Executing queries (projection, filtering, aggregation) against in-memory data

It is designed as a learning exercise for data engineering, parsing, and data processing.

---

## Features

### 1. Data Loading and Storage

- Loads data from a user-provided CSV file.
- Uses `csv.DictReader` to store each row as a `dict`:
  ```python
  List[Dict[str, str]]
  ```
- Each key is a column name; each value is the raw string from the CSV.

### 2. Supported SQL Grammar

Supported general form:

```sql
SELECT <select_list>
FROM <table_name>
[WHERE <column> <operator> <value>];
```

- Semicolon (`;`) at the end is optional.

#### SELECT

- `SELECT *`  
  Returns all columns from the CSV.

- `SELECT col_a, col_b`  
  Returns only the specified columns.

- Aggregation with `COUNT`:
  - `SELECT COUNT(*) FROM data;`
  - `SELECT COUNT(column_name) FROM data;`

> For `COUNT(column_name)`, only **non-empty** values are counted.

#### FROM

- `<table_name>` is any identifier, but in this implementation it is **not** used to locate a file.
- You load the CSV once via command-line argument; all queries must use that name.
- Example:
  ```bash
  python mini_sql_engine.py data.csv
  ```
  Then:
  ```sql
  SELECT * FROM data;
  ```

#### WHERE

- Only a **single condition** is supported.
- Form:
  ```sql
  WHERE column <op> value
  ```
- Supported operators:
  - `=`
  - `!=`
  - `>`
  - `<`
  - `>=`
  - `<=`

- Supported values:
  - Numeric:
    ```sql
    age > 30
    salary <= 50000
    ```
  - String (single quotes):
    ```sql
    country = 'USA'
    status != 'active'
    ```

---

## Usage

### 1. Run the Engine

```bash
python mini_sql_engine.py path/to/your.csv
```

### 2. Example Queries

```sql
SELECT * FROM data;
SELECT name, age FROM data WHERE age > 30;
SELECT COUNT(*) FROM data;
SELECT COUNT(country) FROM data WHERE country = 'India';
```

---

## Error Handling

The engine provides clear errors for:

- Invalid SQL syntax  
- Missing columns  
- Type mismatches (e.g., comparing numeric to non-numeric)

---

## Extending the Project

You may add:

- Multiple WHERE conditions  
- ORDER BY  
- SUM, AVG, MIN, MAX  
- GROUP BY  
- JOIN support  

---

## License

Free for learning and modification.
