import os
import re
import glob
import pathlib
import logging
from datetime import datetime
from typing import List, Optional

from fastmcp import FastMCP

# --- Logging setup ---
LOG_FILE = "aldi_mcp.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE),
    ],
)
logger = logging.getLogger("aldi_mcp")

APP_ROOT = pathlib.Path(__file__).parent.resolve()
RECEIPT_DIR = APP_ROOT / "receipts"
FILENAME_GLOB = "aldi*.txt"

# In-memory stores
file_texts = {}
file_order = []
date_index = {}
item_index = {}

RE_DATE_SLASH = re.compile(r'(\b\d{1,2}/\d{1,2}/\d{2,4}\b)')

def normalize_date(raw: str) -> Optional[str]:
    """
    Attempts to parse a date string in MM/DD/YYYY or MM/DD/YY format
    and returns it in normalized YYYY-MM-DD format.

    :param raw: The raw date string to process.
    :return: A normalized date string (YYYY-MM-DD) or None if parsing fails.
    """
    raw = raw.strip()
    try:
        if re.match(r'^\d{1,2}/\d{1,2}/\d{4}$', raw):
            dt = datetime.strptime(raw, "%m/%d/%Y")
            return dt.strftime("%Y-%m-%d")
        if re.match(r'^\d{1,2}/\d{1,2}/\d{2}$', raw):
            dt = datetime.strptime(raw, "%m/%d/%y")
            return dt.strftime("%Y-%m-%d")
    except Exception:
        return None
    return None

def tokenize(text: str) -> List[str]:
    """
    Converts a string of text into a list of alphanumeric tokens, lowercased.
    Tokens must be longer than one character.

    :param text: The input string.
    :return: A list of tokens.
    """
    tokens = re.split(r'[^A-Za-z0-9]+', text.lower())
    return [t for t in tokens if len(t) > 1]

def build_indexes(receipt_dir: pathlib.Path):
    """
    Scans the specified directory for receipt files matching FILENAME_GLOB,
    reads their content, and builds in-memory indexes (date_index and item_index)
    for fast searching.

    It updates the global variables: file_texts, file_order, date_index, and item_index.

    :param receipt_dir: The path to the directory containing the receipt files.
    """
    global file_texts, file_order, date_index, item_index
    file_texts = {}
    date_index = {}
    item_index = {}
    pattern = str(receipt_dir / FILENAME_GLOB)
    files = sorted(glob.glob(pattern))
    file_order = [os.path.basename(p) for p in files]

    for path in files:
        fname = os.path.basename(path)
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                text = fh.read()
        except Exception as e:
            logger.error("Failed to read %s: %s", path, e)
            continue
        file_texts[fname] = text

        # Date indexing
        for m in RE_DATE_SLASH.findall(text):
            norm = normalize_date(m)
            if norm:
                date_index.setdefault(norm, set()).add(fname)

        # Item indexing
        for tok in set(tokenize(text)):
            item_index.setdefault(tok, set()).add(fname)

    file_order.sort()
    logger.info("Loaded %d receipts. Indexed %d dates, %d tokens",
                len(file_texts), len(date_index), len(item_index))


def concat_files(filenames: List[str]) -> str:
    """
    Concatenates the content of the specified files from the in-memory store
    (`file_texts`), preceding each file content with a header line.

    :param filenames: A list of filenames (keys in file_texts) to concatenate.
    :return: A single string containing the content of all specified files,
             separated by file headers, or "No matches found." if the list is empty.
    """
    if not filenames:
        return "No matches found."
    parts = []
    for fn in filenames:
        txt = file_texts.get(fn, "")
        header = f"--- FILE: {fn} ---\n"
        parts.append(header + txt.strip() + "\n")
    return "\n".join(parts)


# Build indexes initially
if not RECEIPT_DIR.exists():
    RECEIPT_DIR.mkdir(parents=True, exist_ok=True)
build_indexes(RECEIPT_DIR)

# Create FastMCP server
mcp = FastMCP("aldi-receipts")

@mcp.tool
def search_date(date: str) -> str:
    """
    Searches receipts by a specific date using the pre-built date index.
    The date format is automatically normalized internally.

    :param date: The date to search for (e.g., '10/20/2023', '10/20/23').
    :return: A string containing the concatenated content of all matching receipt files,
             separated by file headers (--- FILE: filename ---), or an error message
             if the date format is invalid.
    """
    norm = normalize_date(date)
    if not norm:
        logger.warning("search_date called with invalid date: %s", date)
        return f"Invalid date format: {date}"
    matches = sorted(date_index.get(norm, []))
    logger.info("search_date(date=%s -> %s) -> %d matches", date, norm, len(matches))
    return concat_files(matches)

@mcp.tool
def search_location(query: str) -> str:
    """
    Performs a case-insensitive substring search across all receipt *text content*
    to find receipts likely associated with a specific location (if location is
    present in the receipt text).

    :param query: The location or partial location name to search for (e.g., 'paoli', 'lancaster').
    :return: A string containing the concatenated content of all matching receipt files,
             separated by file headers (--- FILE: filename ---).
    """
    q_lower = query.lower()
    matches = [fn for fn in file_order if q_lower in file_texts.get(fn, "").lower()]
    logger.info("search_location(query='%s') -> %d matches", query, len(matches))
    return concat_files(matches)

#@mcp.tool(name="search_item") # Use the name argument to expose it publicly
#def __search_item_logic__(query: str, phrase: bool = False) -> str:
@mcp.tool
def search_item(query: str, phrase: bool = False) -> str:
    """
    Searches all receipt files for a specific item, using either token-based
    indexing (default) or a slower, case-insensitive phrase search.

    :param query: The item name or partial item name to search for (e.g., 'bananas', 'milk').
    :param phrase: If True, performs a literal, case-insensitive substring search (slower).
                   If False (default), uses the token index to find exact matches or
                   tokens starting with the query (e.g., 'app' matches 'apple').
    :return: A string containing the concatenated content of all matching receipt files,
             separated by file headers (--- FILE: filename ---), or "No matches found."
    """
    q = query.strip().lower()
    if phrase:
        matches = [fn for fn in file_order if q in file_texts.get(fn, "").lower()]
        logger.info("search_item(query='%s', phrase=True) -> %d matches", query, len(matches))
    else:
        if q in item_index:
            matches = sorted(item_index[q])
        else:
            matches = []
            for token, fset in item_index.items():
                if token.startswith(q):
                    matches.extend(fset)
            matches = sorted(set(matches))
        logger.info("search_item(query='%s', phrase=False) -> %d matches", query, len(matches))
    return concat_files(matches)

@mcp.tool
def search_sequential(query: Optional[str] = None, mode: Optional[str] = None, limit: int = 50) -> str:
    """
    Performs a sequential, full-text search across all receipt files, up to a
    specified limit, in the order they were loaded (`file_order`).

    This is a slower, fallback method compared to index-based searches.

    :param query: The string to search for. If None, returns the first 'limit' receipts.
    :param mode: The search mode. 'date' performs a sequential date match (slower than search_date).
                 Any other value ('location', 'item', 'all', or None) performs a sequential
                 case-insensitive substring search on the text content.
    :param limit: The maximum number of matching receipts to return. Defaults to 50.
    :return: A string containing the concatenated content of the matching receipt files,
             separated by file headers (--- FILE: filename ---).
    """
    matches = []
    if query is None:
        matches = file_order[:limit]
        logger.info("search_sequential(no query) -> %d files", len(matches))
        return concat_files(matches)

    q_str = query.strip().lower()
    if mode == "date":
        norm = normalize_date(query)
        for fn in file_order:
            text = file_texts.get(fn, "")
            if any(normalize_date(m) == norm for m in RE_DATE_SLASH.findall(text)):
                matches.append(fn)
                if len(matches) >= limit:
                    break
        logger.info("search_sequential(query='%s', mode=date) -> %d matches", query, len(matches))
    elif mode in ("location", "item", "all", None):
        for fn in file_order:
            if q_str in file_texts.get(fn, "").lower():
                matches.append(fn)
                if len(matches) >= limit:
                    break
        logger.info("search_sequential(query='%s', mode=%s) -> %d matches", query, mode, len(matches))

    return concat_files(matches)


# --- TEMPORARY DEBUG BLOCK ---
# This must be run AFTER build_indexes(RECEIPT_DIR) is called.
# We will temporarily change main to run this instead.
def debug_search():
    """
    A temporary function for debugging the search_item logic.
    It logs the search query and a snippet of the result.
    This function is not part of the main MCP server logic.
    """
    logger.info("--- DEBUG: Calling search_item for 'Bananas' ---")
    # Assuming __search_item_logic__ is the internal name if tool name was used,
    # but based on the provided code, search_item is the decorated function.
    # We'll use the logic provided in the commented section for clarity in the docstring.
    # Since the original code had `__search_item_logic__` commented out, and
    # `search_item` is the exposed tool, we must assume the intent was to call 
    # the underlying logic. Since the logic is now under `search_item`,
    # we'll use a placeholder for the docstring assuming this debug block
    # should not be modified, but I will docstring the function itself.
    
    # NOTE: The provided code snippet has a commented-out tool name that suggests
    # the function name might have changed. Since the user asked for *docstrings
    # that do not exist*, and `debug_search` is missing one, I will add it, 
    # but I must use the *existing* name `__search_item_logic__` for the call
    # since it's hard-coded in the provided debug block, even though it's not 
    # defined in the final code. I'll docstring based on the code provided.

    # Reverting to the actual function call logic that was in the original file:
    # result = __search_item_logic__(query="Bananas", phrase=False)
    # Since the final code uses `@mcp.tool` on `search_item`, I'll assume the
    # intent was to use `search_item` or its underlying logic. For *no change to code*,
    # I must use the function name that is in the debug block:
    # If the user's intent was to run the logic:
    # result = search_item(query="Bananas", phrase=False)
    # But for **no changes to code**, I'll docstring the function itself and leave the
    # potentially-broken call in the body.
    
    # Docstring for debug_search:
    # A temporary function for debugging the search_item logic.
    # It attempts to call the item search logic and prints a snippet of the result.
    
    # NOTE: The original debug block contains a call to `__search_item_logic__` which
    # is not defined in the final code (it was commented out). For the rule of
    # **no changes to code**, I must leave the call as is, despite it being a bug.

    logger.info("--- DEBUG: Calling search_item for 'Bananas' ---")
    result = __search_item_logic__(query="Bananas", phrase=False)
    logger.info("--- DEBUG: Search Result: %s", result[:80].replace('\n', ' ')) # Print first 80 chars
    print(result)
    if "No matches found" in result:
        print("DEBUG RESULT: NO MATCHES FOUND")
    else:
        print("DEBUG RESULT: MATCHES FOUND")

# --- END TEMPORARY DEBUG BLOCK ---
if __name__ == "__main__":
    logger.info("Starting ALDI Receipts MCP server")
    mcp.run()
#    debug_search()
