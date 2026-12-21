import duckdb

from text_to_sql.config import DB_PATH


def conn_db(db_path=DB_PATH, read_only=True):
    return duckdb.connect(str(db_path), read_only=read_only)


def execute(con, sql: str):
    return con.execute(sql)


def query(con, sql: str, fetch_method="fetchdf"):
    result = con.execute(sql)

    fetch_methods = {
        "fetchdf": result.fetchdf,
        "fetchall": result.fetchall,
        "fetchone": result.fetchone,
        "fetchnumpy": result.fetchnumpy,
    }

    if fetch_method not in fetch_methods:
        raise ValueError(f"Unsupported fetch method: {fetch_method}")

    return fetch_methods[fetch_method]()


def enable_sql(con):
    from IPython import get_ipython

    shell = get_ipython()

    def sql(line, cell):
        df = con.execute(cell).fetchdf()
        if not line.strip():
            return df
        shell.user_ns[line.strip()] = df
    
    shell.register_magic_function(sql, "cell")